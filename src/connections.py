import datetime
import threading
import traceback
from time import sleep, time
from DigitalBox.dasConnect import SerialConnect, WifiEsp32Connect
from package.tester._clients.das import DAS
from PyQt6.QtCore import QThread
from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QFont
from . import state
from .styles import ButtonStyleOff2, ButtonStyleOn, ButtonStyleWhite
from .discovery import ScanWorker, get_local_ip, get_scan_config
from .devices import listConnection, serial_port_name
from .helpers import dataFile, listBoxMarks
from .responsive import call_responsive, responsive_sleep


VERSION_READ_ATTEMPTS = 10  # the das service needs a moment after connecting
VERSION_READ_PAUSE = 0.3
VERSION_READ_DEADLINE = 20  # seconds; a box which does not answer must not be asked for minutes
RESET_WAIT = 5  # seconds for the ESP to boot after the das service restart
DAS_IO_TIMEOUT = 8  # seconds; a busy RPi must not block the application for the library default (20 s)
DISCONNECT_TIMEOUT = 6  # seconds to wait for the old box to close


def version_number(value):
    """Version as a number ("3.40" and 3.4 -> 3.4), None when the value is not a version."""
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


class ConnectSignals(QObject):
    """The worker thread reports the result of the connection to the GUI thread."""
    done = pyqtSignal(str, object, object)
    lost = pyqtSignal(object)  # the connection of the given box broke (das service restarted, network down...)


class ConnectionMixin:
    def start_scan(self):
        if not state.PASSWORD:
            self.ip_scanning.setText("RPi password is missing (local_settings.json)")
            return
        self.RefreshingConnection.setEnabled(False)
        self.BoxConnect.clear()
        if self.index_refreshing == 1:
            self.index_refreshing = 0
            self.close_box()
        
        # clear combo but keep editable text if typed
        typed = self.BoxConnect.currentText()
        self.BoxConnect.clear()
        if typed:
            self.BoxConnect.setEditText(typed)
        self.ip_scanning.setText("Scanning network...")
        # create worker and thread
        local_ip = get_local_ip()
        base_ip, start, end = get_scan_config(local_ip)
        self.scanner = ScanWorker(base_ip, start, end, state.PASSWORD)
        self.scan_thread = QThread()
        self.scanner.moveToThread(self.scan_thread)
        self.scan_thread.started.connect(self.scanner.run)
        self.scanner.finished.connect(self.add_ip)
        self.scanner.progress.connect(self.update_progress)
        self.scanner.finished.connect(self.scan_finished)
        self.scan_thread.start()

    def stop_scan(self):
        if self.scanner:
            self.scanner.stop()

    def add_ip(self, results):
        seen_hosts = {
            self.BoxConnect.itemText(index).rsplit(" - ", 1)[0].casefold()
            for index in range(self.BoxConnect.count())
            if self.BoxConnect.itemData(index)
        }
        for result in results:
            try:
                name, ip = result.split("@", 1)
            except ValueError:
                name = ""
                ip = result
            name = name.strip()
            ip = ip.strip()
            host_key = (name or ip).casefold()
            if host_key in seen_hosts:
                continue
            item_text = f'{name} - {ip}' if name else ip
            self.BoxConnect.addItem(item_text, ip)
            seen_hosts.add(host_key)

    def update_progress(self, message):
        self.ip_scanning.setText(message)

    def scan_finished(self):
        self.RefreshingConnection.setEnabled(True)
        self.ip_scanning.setText("Scan finished")
        # cleanup thread
        if self.scan_thread:
            self.scan_thread.quit()
            self.scan_thread.wait()
            self.scan_thread = None
            self.scanner = None

    def start_connect_animation(self):
        """The progress bar (over the connection list) fills slowly while the connection is being opened."""
        self.connectBar.setRange(0, 100)
        self.connectBar.setValue(0)
        self.connectBar.setFormat("Connecting... %p%")
        self.connectBar.setTextVisible(True)
        self.connectBar.setVisible(True)
        self.connectBar.raise_()
        if not hasattr(self, "_connect_timer"):
            self._connect_timer = QTimer(self)
            self._connect_timer.setInterval(100)
            self._connect_timer.timeout.connect(self.advance_connect_animation)
        self._connect_timer.start()

    def advance_connect_animation(self):
        value = self.connectBar.value()
        if value < 95:
            self.connectBar.setValue(min(95, value + max(1, (95 - value) // 15)))

    def stop_connect_animation(self):
        self._connect_timer.stop()
        self.connectBar.setVisible(False)
        self.connectBar.setValue(0)

    def close_box(self):
        """Close the connection with the box; a box which does not answer must not block or raise."""
        box = getattr(self, "box", None)
        if box is None:
            return
        try:
            if threading.current_thread() is threading.main_thread():
                call_responsive(box.disconnect, timeout=DISCONNECT_TIMEOUT)
            else:
                box.disconnect()
        except Exception as error:
            print(f"Closing the box failed: {error}")

    def connectBox(self,CONNECTBOX):
        """Starts connecting: the connection is opened in a worker thread (the window stays responsive and
        the progress bar shows that the connecting is in progress)."""
        self.cancel_connect()  # a new selection replaces the connecting in progress
        rpi_index = self.BoxConnect.findText(CONNECTBOX)
        rpi_ip = self.BoxConnect.itemData(rpi_index) if rpi_index >= 0 else None
        self.backup_save()
        self.save_session()
        self.Connection = CONNECTBOX
        self.startStopSaving.setEnabled(False)
        self.resetExcelParameters()
        if self.index_refreshing >= 1:
            self.DIGITAL_BOX_MAIN.stop()  # a timer can be stopped only in the GUI thread
            self.thread_check_input.clear()  # readings which did not start yet are not needed any more
        state.MAIN_TIME_REFRESHING = 500  # the previous connection may have slowed the refreshing down
        self.DIGITAL_BOX_MAIN.setInterval(state.MAIN_TIME_REFRESHING)
        if not hasattr(self, "_connect_signals"):
            self._connect_signals = ConnectSignals(self)
            self._connect_signals.done.connect(self.connect_finished)
            self._connect_signals.lost.connect(self.connection_lost)
        self._connecting = True
        self.start_connect_animation()
        token = self._connect_token
        self.connectAnimation.start(lambda: self.open_box(CONNECTBOX, rpi_ip, token))

    def cancel_connect(self):
        """GUI thread: forget the connecting in progress (its worker finishes in the background and closes its box)."""
        self._connect_token = getattr(self, "_connect_token", 0) + 1
        if not getattr(self, "_connecting", False):
            return
        self._connecting = False
        self.stop_connect_animation()
        box = getattr(self, "_opening_box", None)
        self._opening_box = None
        if hasattr(box, "abort"):
            box.abort()

    def open_box(self, CONNECTBOX, rpi_ip, token):
        """
        Worker thread (no widget is used here, the result goes to connect_finished):
        - connect digital box with RPI or direct with digital box(serial connection)
        - check if version is correct
        - show warning message if version is not correct  
        """
        save_labels = True  # serial / ESP32: the save labels are reset after connecting
        box = None  # the box of this attempt; it becomes self.box in connect_finished

        def cancelled():
            return token != self._connect_token

        try:
            if self.index_refreshing >= 1:
                # wait for the running reading before the old box is closed
                self.thread_check_input.waitForDone(5000)
                self.reading_inputs = False
                if not cancelled():
                    self.close_box()
            
            serial_port = serial_port_name(CONNECTBOX)
            if not cancelled():
                self.serial_input = None  # digital inputs of the previous box
            if cancelled():
                VERSION = ""
            elif serial_port:
                box = self._opening_box = SerialConnect(serial_port)
                VERSION = box.connect()
                self.watch_box(box)
            elif CONNECTBOX[0:3] =='ESP':
                box = self._opening_box = WifiEsp32Connect(CONNECTBOX.replace('ESP32 - ',''))
                VERSION = box.connect()
                self.watch_box(box)

            elif rpi_ip or CONNECTBOX.startswith("RPI"):
                VERSION = ""
                save_labels = False

                try:
                    box_name = rpi_ip or CONNECTBOX.strip()
                    if box_name.startswith("RPI - "):
                        box_name = box_name[len("RPI - "):].strip()
                    box_name = box_name.rsplit("@", 1)[-1].strip()

                    box = DAS(box_name)
                    das_box = box
                    das_box.auto_recover = False  # a restarted das service must disconnect the box, not silently reconnect
                    das_box.io_timeout = DAS_IO_TIMEOUT  # also for the first requests (a wrong box must not block for 20 s each)
                    try:
                        das_box.disconnect()
                    except Exception:
                        pass

                    das_box.connect()

                    def read_box_version():
                        last_error = None
                        deadline = time() + VERSION_READ_DEADLINE
                        for _ in range(VERSION_READ_ATTEMPTS):
                            if cancelled() or time() > deadline:
                                break
                            try:
                                box_version = das_box.box_version
                                first = box_version[0] if isinstance(box_version, (list, tuple)) and box_version else box_version
                                number = version_number(first)
                                if number:
                                    return f"{number:.2f}"
                            except Exception as e:
                                last_error = e
                            sleep(VERSION_READ_PAUSE)
                        print(f"Version not read (last error: {last_error})")
                        return ""

                    VERSION = read_box_version()
                    if not VERSION and not cancelled():
                        # the ESP may not be in a state to answer: restart the das service (reopens the box) and try again
                        print("Restarting das service to reset the box")
                        try:
                            das_box.restart_service()
                            sleep(RESET_WAIT)
                            VERSION = read_box_version()
                        except Exception as e:
                            print(f"Das service restart failed: {e}")
                    print(f"Read version: '{VERSION}'")

                    das_box.on_connection_lost = lambda: self._connect_signals.lost.emit(das_box)

                except Exception as e:
                    print("RPI connection/version read failed: {}".format(e))
                    VERSION = "fail to read"

            result = (VERSION, save_labels, None, box, token)
        except Exception:
            result = (None, save_labels, traceback.format_exc(), box, token)
        if cancelled():
            # the user went on (refresh / other box): nobody waits for this box any more
            if box is not None:
                try:
                    box.disconnect()
                except Exception:
                    pass
            return
        self._connect_signals.done.emit(CONNECTBOX, rpi_ip, result)

    def connect_finished(self, CONNECTBOX, rpi_ip, result):
        """GUI thread: the connection was opened (or failed) in open_box."""
        VERSION, save_labels, error, box, token = result
        if token != self._connect_token:
            # cancelled after the result was sent
            if box is not None:
                threading.Thread(target=box.disconnect, daemon=True).start()
            return
        self._connecting = False
        self._opening_box = None
        self.stop_connect_animation()
        if box is not None:
            self.box = box
        try:
            if error:
                raise ConnectionError(error)
            if VERSION == "fail to read":
                # the box does not answer: no periodic reading (every request would wait for a timeout)
                try:
                    self.box.disconnect()
                except Exception:
                    pass
                self.BoxConnect.setStyleSheet(ButtonStyleWhite)
                self.BOX_VERSION.setVisible(False)
                self.BOX_VERSION.setFont(QFont('Arial', 14))
                self.BOX_VERSION.setStyleSheet("color: red")
                self.BOX_VERSION.setVisible(True)
                self.BOX_VERSION.setText(f"Can not connect to {CONNECTBOX}")
                raise ConnectionError(f"Can not connect to {CONNECTBOX}")
            self.ip_scanning.setVisible(False)
            if save_labels:
                self.label_errorSaveFile.setVisible(False)
                self.label_saveFile.setVisible(True)
            if self.box_is_connected == 0:
                self.box_is_connected = 1
                self.index_on_off = 1
                self.on_off.setIcon(self.iconOn)
            
            if version_number(VERSION) is not None and version_number(VERSION) >= float(state.VERZIJA_RPI):
                    self.BOX_VERSION.setVisible(False)
                    self.warningMessagePot.setVisible(False)
                    self.warningMessageDac.setVisible(False)
                    self.BoxConnect.setStyleSheet(ButtonStyleOn)
                    self.BOX_VERSION.setFont(QFont('Arial', 10))
                    self.BOX_VERSION.setStyleSheet("color: palette(window-text)")
                    self.BOX_VERSION.setVisible(True)
                    self.BOX_VERSION.setText(f"ARDUINO MEGA/ESP32 SW = {VERSION}")
            else:
                self.BOX_VERSION.setVisible(False)
                self.BOX_VERSION.setFont(QFont('Arial', 14))
                self.BOX_VERSION.setStyleSheet("color: red")
                self.BOX_VERSION.setVisible(True)
                self.BOX_VERSION.setText(
                    f"Digital box version: {VERSION or 'not received'}. Required: >= {state.VERZIJA_ESP}. "
                    f"Please update the digital box or use a compatible GUI version."
                )
            print('connect')
            self.BoxConnect.setStyleSheet(ButtonStyleOn)
            #self.connectAnimation.start(self.animationConnect)
            self.index_refreshing +=1
            self.DIGITAL_BOX_MAIN.start()
            self.dateTimeTimer.start()
            #self.on_off.setIcon(self.iconOn)
            self.ButtonG800.setStyleSheet(ButtonStyleOff2)
            self.ButtonBIO24.setStyleSheet(ButtonStyleOff2)
            self.ButtonHusaModel.setStyleSheet(ButtonStyleOff2)
            self.ButtonStatusAutoTests.setStyleSheet(ButtonStyleOff2)
            self.ButtonDacSet.setStyleSheet(ButtonStyleOff2)
            self.ButtonSetPot.setStyleSheet(ButtonStyleOff2)
            self.ButtonSetDac.setStyleSheet(ButtonStyleOff2)
            self.ButtonAutomation.setStyleSheet(ButtonStyleOff2)
            self.warningMessageAddFunction.setStyleSheet("color: palette(window-text)")
            self.warningMessageAddFunction.setText("ADDITIONAL FUNCTIONS")     
            self.session_connection = {"text": CONNECTBOX, "ip": rpi_ip}
            self.pots_active = True  # the digital pot sliders get the active look
            self.apply_pot_tables()
            self.restore_session()
        except Exception:
            #VERSION = None
            x = datetime.datetime.now()
            dateAndTime = x.strftime("%c")
            with open('check_error.txt', 'a') as f:
                f.write(f'{state.errorNumber}{dateAndTime}{state.errorNumber}\n')
                f.write(f'Das service is not connected to this ip {CONNECTBOX[6:]} \n')
                f.write('Solution:\n')
                f.write(f'-- Open supervisor {CONNECTBOX[6:]}:9001 (copy ip to this ip to browser) and check das service \n')
                f.write('-- Reset das service.Das service must be in running state \n')
                f.write('-- Computer and RPI must be in the same domain \n')
                f.write(f'-- RPI(das {state.VERZIJA_RPI}), digital box(third generation) and tester({state.VERZIJA_RPI}) must be updated \n')
                f.write(f'{state.errorNumber*2}\n')
                f.write(traceback.format_exc())
                f.write(f'{state.errorNumber*2}\n')
            f.close()
        self.connectParameters = 1
        self.box_is_connected +=1
        if self.box_is_connected >=2:
            self.box_is_connected =0

    def watch_box(self, box):
        """A box that stops answering (cable unplugged, WiFi gone) is reported to the GUI thread."""
        box.on_connection_lost = lambda: self._connect_signals.lost.emit(box)

    def connection_lost(self, box):
        """GUI thread: the box stopped answering -> disconnect the same way as the refresh button does."""
        if box is not self.box or self.index_refreshing < 1:
            return
        self.DIGITAL_BOX_MAIN.stop()
        self.dateTimeTimer.stop()
        self.refreshSaveData.stop()
        self.thread_check_input.clear()
        self.BoxRefreshing()
        self.startStopSaving.setEnabled(False)
        self.BOX_VERSION.setFont(QFont('Arial', 14))
        self.BOX_VERSION.setStyleSheet("color: red")
        self.BOX_VERSION.setText("Connection to the box lost")
        self.BOX_VERSION.setVisible(True)

    def BoxRefreshing(self):
        """
        - refresh box connection,digital pot table and select marks
        """
        self.cancel_connect()  # refresh also ends a connecting which waits for a box that does not answer
        self.backup_save()
        self.BoxConnect.setStyleSheet(ButtonStyleWhite)   
        self.BoxMarks.setStyleSheet(ButtonStyleWhite)
        self.resetExcelParameters()
        self.reset_digital_pot_view()
        self.indexButtonSave = 0
        self.repeatSaveData = 0
        self.ip_scanning.setVisible(True)
        self.BoxConnect.clear()
        self.start_scan()
        self.BoxConnect.addItems(listConnection())
        if  self.index_refreshing == 0:
            self.ExcelFile.clear()
            #self.BoxMarks.clear()
            #self.SelectPotTable.clear()
            #self.BoxMarks.addItems(listBoxMarks())
            #self.SelectPotTable.addItems(listDigitalPotTable())
            self.ExcelFile.addItems(dataFile())
            self.BOX_VERSION.setVisible(False)
        else:
            self.DIGITAL_BOX_MAIN.stop()  # no box access while the window waits for the worker thread to finish
            self.ReadSetPotDac.stop()     # the pot/dac table timer writes to the box as well
            self.labelTableOpenError.setVisible(False)
            responsive_sleep(2)
            self.index_refreshing +=1
            self.refreshSaveData.stop()
            #self.iconSaveData.addPixmap(QtGui.QPixmap(os.path.abspath(f'{IMAGE_PATH_OTHER}/SaveOff.png')))
            #self.startStopSaving.setIcon(self.iconSaveData)
            self.startStopSaving.setEnabled(False)
            self.DIGITAL_BOX_MAIN.stop()
            self.dateTimeTimer.stop()
            self.DIGITAL_BOX_MAIN.setInterval(1000)
            #self.BoxMarks.clear()
            self.ExcelFile.clear()
            #self.SelectPotTable.clear()
            self.label_connect.setText('BOX CONNECT')
            self.label_marks.setText('SELECT MARKS')
            self.BoxConnect.addItems(listConnection())
            self.BoxMarks.addItems(listBoxMarks())
            self.BoxMarks.setStyleSheet(ButtonStyleWhite)
            self.ExcelFile.setStyleSheet(ButtonStyleWhite)
            self.ExcelFile.addItems(dataFile())
            #self.SelectPotTable.addItems(listDigitalPotTable())
            #for index,TablePot in enumerate(listDigitalPotTable()):
                #getattr(self, f'labelDigitalPot{index}').setStyleSheet(MainScreenStyle)
                #getattr(self, f'digital_pot{index}').setStyleSheet(MainScreenStyle)
            #self.AllTable = listDigitalPotTable()
            #self.on_off.setIcon(self.iconOff)
            """ 
            for index in range(8):
                getattr(self, f'OUT{index}').setStyleSheet(ButtonStyleOff2)
                getattr(self, f'OUT{index}').setIcon(self.iconSwitchOff)
                
            for index in range(6):
                getattr(self, f'digital_pot{index}').setStyleSheet(ButtonStyleWhite)
                getattr(self, f'digital_pot{index}').value()
                #getattr(self, f'digital_pot{index}').setEnabled(False)
                getattr(self, f'lcdNumber_digital_pot{index}').display(0)
            """
            for index in range(4):
                self.index_auto[index] = 0
                getattr(self, f'AUTO{index+1}').setStyleSheet(ButtonStyleOff2)
            responsive_sleep(1)
            self.close_box()
            #print('disconnected')
    
        if self.index_refreshing >=2:
            self.index_refreshing =0

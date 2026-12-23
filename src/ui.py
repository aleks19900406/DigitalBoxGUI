import datetime
import ipaddress
import os
import shlex
import subprocess
import sys
import traceback
from contextlib import contextmanager
from pathlib import Path
from time import time
from PyQt6 import QtGui
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMessageBox, QPushButton, QSizePolicy, QVBoxLayout, QWidget
from PyQt6.uic import loadUi
from PyQt6.QtCore import QThread, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QMessageBox
from PyQt6.QtCore import QDateTime, QLocale, QSettings, QThreadPool, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices, QFont
from DigitalBox.lib import select_model, select_model_LB, select_system
from . import icons, state
from .paths import BOX_MARKS_PATH, DATA_SAVE, OVEN_DEVICE_CONNECT_PATHS, QT_DESIGNER, SERVICES_DEFAULT_IP, SERVICES_PORT, update_command
from .watcher_panel import WatcherPanel
from .switch_painter import IndicatorPainter, SwitchPainter
from .styles import ButtonStyleOff2, ButtonStyleOn, ButtonStyleOn2, ButtonStyleWhite, MainScreenStyle, apply_theme, apply_titlebar, flatten_displays, saved_theme
from .workers import Worker
from .responsive import responsive_sleep
from .responsive import responsive_sleep as sleep  # a pause which does not freeze the window
from .temperature_ramp import TemperatureRampDialog
from .temperature_regulation import TemperatureRegulationDialog
from .output_toggle import OutputToggleDialog
from .devices import listConnection
from .helpers import dataFile, listBoxMarks, listDigitalPotTable
from .box_marks import box_mark_name, load_box_mark
from .connections import ConnectionMixin
from .saving import SavingMixin
from .digital_controls import DigitalControlsMixin
from .analog_controls import AnalogControlsMixin
from .session import SessionMixin
from .layout_mode import LayoutModeMixin, FULL_SYSTEMS_LABEL, FULL_WINDOW_WIDTH, FULL_WINDOW_HEIGHT
from .compact_layout import compact_layout_wanted, enlarge_dialog
from .layout_editor import LayoutEditMixin
from .scaling import fit_window_to_screen
from .heater_systems import load_heater_systems

TOP_BAR_HEIGHT = 48  # box version (left) and clock (right), in the corners of the window


class MainWindow(ConnectionMixin, SavingMixin, DigitalControlsMixin, AnalogControlsMixin, SessionMixin, LayoutModeMixin, LayoutEditMixin, QMainWindow):
    saveFinished = pyqtSignal(str)   # emitted from the save thread, handled in the GUI thread

    def __init__(self):
        super().__init__()
        self.saveFinished.connect(self.onSaveFinished)
        Window1 = QT_DESIGNER / 'Main_screen.ui'
        loadUi(str(Window1),self)
        flatten_displays(self)
        f = open("check_error.txt", "w")
        f.write("")
        f.close()
        self.refreshSaving = 1000
        self.index_on_off = 0
        self.index_out = [0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]
        self.index_auto =[0,0,0,0]
        self.index_extras = [0,0,0,0,0,0,0,0,0,0]
        #####################auto button##################
        count = 4
        self.read_input = [0] * 32   # adjust size to your actual number of inputs
        # defaults so saving works before the first successful device read
        self.read_adc_all = [0, 0, 0, 0]
        self.read_pwm_all = [{'f': 0, 'd': 0}, {'f': 0, 'd': 0}]
        self.readVoltage = [0, 0, 0, 0]
        self.readPwm1 = [0, 0]
        self.readPwm2 = [0, 0]
        self.readPwmOld = [0, 0]
        self.readDigitalPot0 = self.readDigitalPot1 = self.readDigitalPot2 = 0
        self.readDigitalPot3 = self.readDigitalPot4 = self.readDigitalPot5 = 0
        self.readDac0 = self.readDac1 = self.readDac2 = self.readDac3 = 0
        self.readDac4 = self.readDac5 = self.readDac6 = self.readDac7 = 0
        self.signal_on = [0] * count
        self.signal_off = [0] * count
        self.periode = [0] * count
        self.current_output = [None] * count
        self.output_start = [None] * count
        self.pulse_start = [None] * count
        self.pulse_ticks = [0] * count
        self.pulse_last_input = [False] * count
        self.param_auto1 = 0
        self.param_auto2 = 0
        self.param_auto3 = 0
        self.param_auto4 = 0
        ##################################################
        self.connectParameters = 0
        self.box_is_connected = 0
        self.index_refreshing = 0
        self.digitalPotChange = 0
        self.digitalPotIndex = 0
        self.box_busy = False  # a long operation on the box (husa model, pyro system) is running
        self.indexSaveData = 0
        self.indexButtonSave = 0
        self.repeatSaveData = 0
        self.indexBackup = 0
        self.indexUpdate = 0
        self.session_connection = None
        self.session_box_mark = None
        self.box_mark_data = None
        self._pot_connected = set()
        self.pots_active = False
        self.active_pots = None  # None = all sliders, otherwise indexes of sliders with a name in the box marks
        self._restoring_session = False
        self.heater_systems = []
        self.serial_input = None
        self.setWindowTitle(f'DIGITAL BOX MAIN {state.DIGITAL_BOX_VERSION}')
        self.setGeometry(150, 40, 1530, 1050)
        self.enable_screen_scaling()
        fit_window_to_screen(self, FULL_WINDOW_WIDTH, FULL_WINDOW_HEIGHT, 150, 40)
        self.setup_watcher_panel()
        #self.setSizeIncrement(1920, 1080)
        # bigger digital input/output buttons so longer box marks are not cut off
        self.indicator_painter = IndicatorPainter(self)
        for index in range(32):
            button = getattr(self, f'INPUT_{index}')
            column = (button.x() - 20) // 70
            button.setGeometry(15 + column * 76, button.y() - 2, 70, 36)
            button.installEventFilter(self.indicator_painter)
        for index in range(16):
            button = getattr(self, f'OUT{index}')
            column = (button.x() - 660) // 90
            button.setGeometry(645 + column * 90, button.y() - 2, 82, 44)
        lines = [frame for frame in self.findChildren(QFrame)
                 if type(frame) is QFrame and frame.frameShape() in (QFrame.Shape.HLine, QFrame.Shape.VLine)]
        for line in lines:
            line.lower()
        for label in self.findChildren(QLabel):
            if label.text() and any(line.geometry().intersects(label.geometry()) for line in lines):
                label.setProperty("sectionTitle", True)
        self.setStyleSheet(MainScreenStyle)
        self.setup_theme_button()
        self.setup_temperature_ramp()
        self.on_off.clicked.connect(self.button_OnOff)
        self.RefreshingConnection.clicked.connect(self.BoxRefreshing)
        self.SetPwmBar1.valueChanged.connect(self.SetFrequencyBar1)
        self.SetPwmBar2.valueChanged.connect(self.SetFrequencyBar2)
        ################## ERROR MESSAGE #########################################
        self.BOX_VERSION.setVisible(False)
        self.BOX_VERSION.setFont(QFont('Arial', 14))
        self.BOX_VERSION.setStyleSheet("color: red")
        self.warningMessagePot.setVisible(False)
        self.warningMessagePot.setFont(QFont('Arial', 12))
        self.warningMessagePot.setStyleSheet("color: red")
        self.warningMessageDac.setVisible(False)
        self.warningMessageDac.setFont(QFont('Arial', 12))
        self.warningMessageDac.setStyleSheet("color: red")
        self.label_errorSaveFile.setVisible(False)
        self.label_errorSaveFile.setFont(QFont('Arial', 12))
        self.label_errorSaveFile.setStyleSheet("color: red")
        self.labelTableOpenError.setVisible(False)
        self.labelTableOpenError.setFont(QFont('Arial', 20))
        self.labelTableOpenError.setStyleSheet("color: red")
        self.connectBar.setVisible(False)
        self.digital_input_label_geometry = self.label_marks_2.geometry()
        self.digital_input_systems_geometry = FULL_SYSTEMS_LABEL
        self.digital_input_label_alignment = self.label_marks_2.alignment()
        self.digital_input_label_font = self.label_marks_2.font()
        self.label_marks_2.setWordWrap(True)
        ################## DIGITAL OUTPUT #########################################
        self.OUT0.clicked.connect(self.output0)
        self.OUT1.clicked.connect(self.output1)
        self.OUT2.clicked.connect(self.output2)
        self.OUT3.clicked.connect(self.output3)
        self.OUT4.clicked.connect(self.output4)
        self.OUT5.clicked.connect(self.output5)
        self.OUT6.clicked.connect(self.output6)
        self.OUT7.clicked.connect(self.output7)
        self.OUT8.clicked.connect(self.output8)
        self.OUT9.clicked.connect(self.output9)
        self.OUT10.clicked.connect(self.output10)
        self.OUT11.clicked.connect(self.output11)
        self.OUT12.clicked.connect(self.output12)
        self.OUT13.clicked.connect(self.output13)
        self.OUT14.clicked.connect(self.output14)
        self.OUT15.clicked.connect(self.output15)
        for index in range(16):
            getattr(self, f'OUT{index}').clicked.connect(self.save_session)
        #######################AUTO BUTTON #######################################
        self.AUTO1.clicked.connect(self.buttonAuto1)
        self.AUTO2.clicked.connect(self.buttonAuto2)
        self.AUTO3.clicked.connect(self.buttonAuto3)
        self.AUTO4.clicked.connect(self.buttonAuto4)
        for auto_button in (self.AUTO1, self.AUTO2, self.AUTO3, self.AUTO4):
            auto_button.setEnabled(False)
        ###################### BUTTON OPEN ADDITIONAL SCREEN ######################
        self.ButtonHusaModel.clicked.connect(self.buttonHusaModel)
        self.ButtonG800.clicked.connect(self.buttonG800)
        self.ButtonBIO24.clicked.connect(self.buttonBio24)
        self.ButtonStatusAutoTests.clicked.connect(self.buttonStatusAutoTests)
        self.ButtonDacSet.clicked.connect(self.buttonDacSet)
        self.ButtonSetPot.clicked.connect(self.buttonSetPot)
        self.ButtonSetDac.clicked.connect(self.buttonSetDac)
        self.ButtonAutomation.clicked.connect(self.buttonAutomation)
        self._device_connect_process = None
        self._device_connect_timer = QTimer(self)
        self._device_connect_timer.setInterval(500)
        self._device_connect_timer.timeout.connect(self.check_device_connect)
        self.ConnectToDevice.clicked.connect(self.open_device_connect)
        self.ConnectToDevice.setStyleSheet(ButtonStyleOff2)
        #self.ButtonCreateAutoTest.clicked.connect(self.buttonCreateAutoTest)
        self.ButtonCreateAutoTest.setVisible(False)
        self.barOpenAutoTest.setVisible(False)
        self.SetEnvirement.setVisible(False)
        self.setEnvironmentText.setVisible(False)
        self.update_gui.clicked.connect(self.updateGui)
        self.update_gui.setStyleSheet(ButtonStyleOff2)
        ########################### BOX CONNECTED #################################
        self.BoxConnect.textActivated.connect(self.connectBox)
        self.BoxConnect.setEditable(True)
        self.BoxConnect.setStyleSheet(ButtonStyleWhite)
        self.BoxMarks.textActivated.connect(self.boxMarks)
        self.BoxMarks.setEditable(True)
        self.BoxMarks.setStyleSheet(ButtonStyleWhite)
        self.BoxMarks.addItems(listBoxMarks())
        self.ExcelFile.addItems(dataFile())
        ##################### SAVE DATA ##########################################
        self.ExcelFile.textActivated.connect(self.excelFile)
        self.ExcelFile.setEditable(True)
        self.ExcelFile.setStyleSheet(ButtonStyleWhite)
        self.startStopSaving.clicked.connect(self.startStopSave)
        self.startStopSaving.setEnabled(False)
        self.backupSave.setVisible(False)
        self.backupSave.setStyleSheet("color: red")
        ################### TIMER ################################################
        self.saveBarThread = QThread()
        self.worker = Worker()
        self.worker.stepIncreased.connect(self.SaveBarShow)
        self.worker.moveToThread(self.saveBarThread)
        self.saveBarThread.started.connect(self.worker.task)
        self.worker.finished.connect(self.saveBarThread.quit)
        self.DIGITAL_BOX_MAIN = QTimer()
        self.DIGITAL_BOX_MAIN.timeout.connect(self.timerDigitalBox)  # 
        self.DIGITAL_BOX_MAIN.setInterval(state.MAIN_TIME_REFRESHING)
        self.ReadSetPotDac = QTimer()
        self.ReadSetPotDac.timeout.connect(self.timerCreatePotDacTable)  # 
        self.ReadSetPotDac.setInterval(state.MAIN_TIME_REFRESHING)
        self.refreshSaveData = QTimer()
        self.refreshSaveData.timeout.connect(self.savingData)  # 
        self.refreshSaveData.setInterval(state.MAIN_TIME_REFRESHING)
        self.dateTimeTimer = QTimer()
        self.dateTimeTimer.timeout.connect(self.showTime)  # 
        self.dateTimeTimer.setInterval(state.MAIN_TIME_REFRESHING)
        self.thread_check_input = QThreadPool()
        # one reader at a time: slow answers of the box must not pile up tasks and threads
        self.thread_check_input.setMaxThreadCount(1)
        self.reading_inputs = False
        #self.time_show = QThreadPool()
        self.saveDataThread = QThreadPool()
        self.connectAnimation = QThreadPool()
        ###########################################################################
        self.savingBar.setVisible(False)
        ############################## BUTTON ICON ###############################
        self.set_save_icon("off")
        self.iconSwitchOff = icons.switch_icon(False)
        self.iconSwitchOn = icons.switch_icon(True)
        self.iconOff = icons.power_icon(False)
        self.iconOn = icons.power_icon(True)
        self.on_off.setIcon(self.iconOff)
        self.RefreshingConnection.setIcon(icons.refresh_icon())
        self.update_gui.setIcon(icons.update_icon())
        for button in (self.on_off, self.RefreshingConnection, self.startStopSaving):
            button.setIconSize(QSize(46, 46))
        self.on_off.setToolTip("Box ON / OFF")
        self.switch_painter = SwitchPainter(self)
        for index in range(16):
            button = getattr(self, f'OUT{index}')
            button.setIconSize(QSize(26, 13))
            button.setIcon(self.iconSwitchOff)
            button.setStyleSheet(ButtonStyleOff2)
            button.installEventFilter(self.switch_painter)
        self.scan_thread = None
        self.scanner = None
        self.worker = Worker()
        self.worker.stepIncreased.connect(self.SaveBarShow)
        self.worker.moveToThread(self.saveBarThread)
        self.saveBarThread.started.connect(self.worker.task)
        self.ip_scanning.setVisible(True)
        self.setup_layout_mode()
        self.apply_pot_tables()
        self.start_scan()
        self.BoxConnect.addItems(listConnection())

    def open_device_connect(self):
        process = getattr(self, "_device_connect_process", None)
        if process is not None and process.poll() is None:
            return
        executable = next((path for path in OVEN_DEVICE_CONNECT_PATHS if path.is_file()), None)
        if executable is None:
            locations = "\n".join(str(path) for path in OVEN_DEVICE_CONNECT_PATHS)
            QMessageBox.warning(self, "ConnectToDevice", f"OvenDeviceConnect.exe ni najden.\n\n{locations}")
            return
        try:
            process = subprocess.Popen(
                [str(executable), "--single-window"],
                cwd=str(executable.parent),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as error:
            QMessageBox.warning(self, "ConnectToDevice", f"OvenDeviceConnect.exe ni bilo mogoce zagnati.\n\n{error}")
            return
        self._device_connect_process = process
        self.ConnectToDevice.setStyleSheet(ButtonStyleOn2)
        self._device_connect_timer.start()

    def check_device_connect(self):
        if self._device_connect_process is None or self._device_connect_process.poll() is None:
            return
        self._device_connect_timer.stop()
        self._device_connect_process = None
        self.ConnectToDevice.setStyleSheet(ButtonStyleOff2)

    def closeEvent(self, event):
        """
        show the message when you close the application
        """
        self.DIGITAL_BOX_MAIN.stop()
        if not self.indexUpdate:
            close = QMessageBox()
            close.setText("Are you sure you want to close digital box ?")
            close.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
            close = close.exec()
            if  close == QMessageBox.StandardButton.Yes:
                self.save_session()
                #close all screen if main app close
                try:
                    if self.indexButtonSave == 1: #backup
                        self.wb.save(f"{DATA_SAVE}/{self.fileName}_backup.csv")
                        
                except PermissionError:
                    self.wb.save(f"{DATA_SAVE}/{self.fileName}_backup.csv")
                
                with open("check_error.txt") as f:
                    with open("ALL_ERROR.txt", "a") as f1:
                        for line in f:
                            f1.write(line)
                self.watcher_panel.stop()
                event.accept()
                state.mainWindow.close()
                state.HusaModelWindow.close()
                state.deviceG800.close()
                state.PyroSetSystem.close()
                state.SetDacValue.close()
                state.PotTableSet.close()
                state.DacTableCreate.close()
                state.RunAutoTest.close()
                state.deviceBio24.close()
                
                
            else:
                event.ignore()
                if self.index_refreshing == 1:
                    self.DIGITAL_BOX_MAIN.start()

    def timerCreatePotDacTable(self):
        """
        run in timer set Dac and Pot table
        """
        try:
            self.createPotTable()
            self.createDacTable()
        except (ConnectionError, TimeoutError) as error:
            print(f'box does not answer: {error}')
        except Exception:
            print(f'pot/dac table failed: {traceback.format_exc()}')

    def set_save_icon(self, state):
        """Icon of the SAVE button: 'off' (not saving), 'on' / 'alt' (saving; the two blink)."""
        icons.set_save_icon(self.startStopSaving, state)

    def showTime(self):
        """
        Blink of the SAVE icon (called every second while a box is connected); the saved rows use self.time
        """
        self.time=QDateTime.currentDateTime()
        if  self.indexButtonSave == 1:
            self.set_save_icon("on" if (self.index_extras[5] % 2) == 0 else "alt")
        self.index_extras[5] += 1
        if self.index_extras[5] >=2:
            self.index_extras[5] =0

    def timerDigitalBox(self):
        """
        Main timer
        """
        
        if self.digitalPotIndex == 0 and not self.box_busy:
          
            tbegin = time()
            try:
                #self.time_show.start(self.showTime)
                self.check_output()
                self.set_voltage()
                self.set_pwm1()
                self.set_pwm2()
                self.set_frequency_and_duty_old()
                self.input_state_indicate()
                if not self.reading_inputs:  # the previous reading is still running -> skip this one
                    self.reading_inputs = True
                    self.thread_check_input.start(self.check_all_input)
                tend = time()
                print('time main box',int((tend-tbegin)*1000),'ms','interval:',state.MAIN_TIME_REFRESHING)
                
                # increase main time refreshing if function executing to long (but not without a limit)
                if  (tend-tbegin)*1000 >= state.MAIN_TIME_REFRESHING:
                    self.digitalPotChange = 1
                    state.MAIN_TIME_REFRESHING = min(state.MAIN_TIME_REFRESHING + 100, state.MAX_TIME_REFRESHING)
                    self.DIGITAL_BOX_MAIN.setInterval(state.MAIN_TIME_REFRESHING)
                # decrease main time refreshing if execute function is short
                else:
                    if (tend-tbegin)*1000 < state.MAIN_TIME_REFRESHING - 100:
                        self.DIGITAL_BOX_MAIN.setInterval(state.MAIN_TIME_REFRESHING)
                        state.MAIN_TIME_REFRESHING -= 100
                        self.digitalPotChange = 0
                
            # the box does not answer: the connection is closed by connection_lost (no traceback every tick)
            except (ConnectionError, TimeoutError) as error:
                print(f'box does not answer: {error}')
            # save value error to check_error.txt file
            except ValueError:
                x = datetime.datetime.now()
                dateAndTime = x.strftime("%c")
                with open('check_error.txt', 'a') as f:
                    f.write(f'{state.errorNumber}{dateAndTime}{state.errorNumber}\n')
                    f.write('!!! Can not set any parameters(set_voltage,set_pwm1,2...)!!!\n')
                    f.write('Solution:\n')
                    f.write(f'-- Check digital box version(RPI - {state.VERZIJA_RPI} ESP - {state.VERZIJA_ESP}) and\n')
                    f.write(f'{state.errorNumber*2}\n')
                    f.write(traceback.format_exc())
                    f.write(f'{state.errorNumber*2}\n')
                    f.close()
            except:
                with open('check_error.txt', 'a') as f:
                    f.write(traceback.format_exc())
                f.close()

    def setup_temperature_ramp(self):
        """Button that opens the temperature ramp (slider moves slowly from the start to the end temperature)."""
        self.rampButton = QPushButton('TEMP RAMP', self.content_widget)
        self.rampButton.setObjectName('rampButton')
        self.rampButton.setGeometry(440, 58, 86, 38)
        self.rampButton.show()
        self.rampButton.setStyleSheet(ButtonStyleOff2)
        self.rampDialog = TemperatureRampDialog(self)
        self.rampButton.clicked.connect(self.rampDialog.open_dialog)
        self.rampDialog.runningChanged.connect(
            lambda running: self.rampButton.setStyleSheet(ButtonStyleOn2 if running else ButtonStyleOff2))
        # REG TEMP: the slider moves up and down between two temperatures until it is stopped
        self.regButton = QPushButton('REG TEMP', self.content_widget)
        self.regButton.setObjectName('regButton')
        self.regButton.setGeometry(530, 58, 86, 38)
        self.regButton.show()
        self.regButton.setStyleSheet(ButtonStyleOff2)
        self.regDialog = TemperatureRegulationDialog(self)
        self.regButton.clicked.connect(self.regDialog.open_dialog)
        self.regDialog.runningChanged.connect(
            lambda running: self.regButton.setStyleSheet(ButtonStyleOn2 if running else ButtonStyleOff2))
        # TOGGLE OUTPUT: an output (or the ON/OFF button) is switched on and off again and again until it is stopped
        self.toggleButton = QPushButton('TOGGLE OUT', self.content_widget)
        self.toggleButton.setObjectName('toggleButton')
        self.toggleButton.setGeometry(895, 737, 90, 34)
        self.toggleButton.show()
        self.toggleButton.setStyleSheet(ButtonStyleOff2)
        self.toggleDialog = OutputToggleDialog(self)
        self.toggleButton.clicked.connect(self.toggleDialog.open_dialog)
        self.toggleDialog.runningChanged.connect(
            lambda running: self.toggleButton.setStyleSheet(ButtonStyleOn2 if running else ButtonStyleOff2))
        # SERVICES: opens the web page where the services of the box can be restarted after an error
        self.servicesButton = QPushButton('SERVICES', self.content_widget)
        self.servicesButton.setObjectName('servicesButton')
        self.servicesButton.setGeometry(1415, 106, 111, 30)
        self.servicesButton.setToolTip('Choose the box and open its page (restart the services after an error)')
        self.servicesButton.show()
        self.servicesButton.setStyleSheet(ButtonStyleOff2)
        self.servicesButton.clicked.connect(self.open_services)

    def open_services(self):
        """Ask which box (the scanned ones, the connected one is preselected; an IP can be typed too) and open
        the page for restarting its services in the browser."""
        settings = QSettings('DigitalBox', 'BOX_GUI')
        boxes = {}  # list text -> ip
        for index in range(self.BoxConnect.count()):
            ip = self.BoxConnect.itemData(index)
            if isinstance(ip, str) and ip:
                boxes[self.BoxConnect.itemText(index)] = ip
        last_ip = str(settings.value('services_ip', SERVICES_DEFAULT_IP))
        if last_ip not in boxes.values():
            boxes[last_ip] = last_ip
        current = str(getattr(self, 'Connection', ''))
        names = list(boxes)
        start = names.index(current) if current in boxes else next(
            (position for position, name in enumerate(names) if boxes[name] == last_ip), 0)
        dialog = QInputDialog(self)
        dialog.setWindowTitle('SERVICES')
        dialog.setLabelText('Choose the box or type its IP:')
        dialog.setComboBoxItems(names)
        dialog.setComboBoxEditable(True)
        dialog.setTextValue(names[start])
        if compact_layout_wanted():
            enlarge_dialog(dialog)
        if dialog.exec() != QInputDialog.DialogCode.Accepted:
            return
        choice = dialog.textValue()
        ip = boxes.get(choice, choice).strip()
        try:
            ip = str(ipaddress.ip_address(ip))
        except ValueError:
            QMessageBox.warning(self, 'SERVICES', f'"{ip}" is not a valid IP address.')
            return
        settings.setValue('services_ip', ip)
        url = f'http://{ip}:{SERVICES_PORT}/'
        if not QDesktopServices.openUrl(QUrl(url)):
            QMessageBox.warning(self, 'SERVICES', f'The browser could not be opened.\n\n{url}')

    def setup_theme_button(self):
        """Button for switching between the light and the dark theme (choice is remembered)."""
        self.themeButton = QPushButton(self.content_widget)
        self.themeButton.setObjectName('themeButton')
        self.themeButton.setGeometry(1415, 160, 111, 38)
        self.themeButton.show()
        self.themeButton.setStyleSheet(ButtonStyleOff2)
        self.themeButton.clicked.connect(self.toggle_theme)
        self.update_theme_button()

    def toggle_theme(self):
        apply_theme("light" if saved_theme() == "dark" else "dark")
        self.update_theme_button()
        apply_titlebar(self)

    def showEvent(self, event):
        super().showEvent(event)
        apply_titlebar(self)

    def update_theme_button(self):
        dark = saved_theme() == "dark"
        self.themeButton.setText("Light theme" if dark else "Dark theme")
        self.themeButton.setIcon(icons.theme_icon(dark))
        self.themeButton.setIconSize(QSize(16, 16))

    def boxMarks(self,BOXMARKS):
        """
        load the box marks data/boxMarks/<name>.json and write its names to the GUI
        """
        try:
            data = load_box_mark(BOXMARKS)
            self.BoxMarks.setStyleSheet(ButtonStyleOn)
            self.box_mark_data = data
            self.session_box_mark = BOXMARKS
            self.heater_systems = load_heater_systems(BOXMARKS)
            self.show_detected_heaters([])
            for auto_index in range(1, 5):
                self.index_auto[auto_index - 1] = 0
                setattr(self, f'param_auto{auto_index}', 0)
                button = getattr(self, f'AUTO{auto_index}')
                button.setText(f'AUTO{auto_index}')
                button.setStyleSheet(ButtonStyleOff2)
                button.setEnabled(False)
            self.save_session()
            self.io_show_all = False
            self.active_pots = None
            self.update_digital_pot_visibility()
            if 'INPUT' in data:
                for index in range(state.DigitalInput):
                    getattr(self, f'INPUT_{index}').setText(box_mark_name(data, 'INPUT', index, f'IN{index}'))
            if 'OUTPUT' in data:
                for index in range(16):
                    getattr(self, f'OUT{index}').setText(box_mark_name(data, 'OUTPUT', index, f'out{index}'))
            if 'DIGITAL_POT' in data:
                pot_names = data['DIGITAL_POT']
                self.active_pots = [index for index in range(6) if index < len(pot_names) and pot_names[index]]
                self.update_digital_pot_visibility()
                try:
                    for index in range(6):
                        label = getattr(self, f'labelDigitalPot{index}')
                        label.setText(box_mark_name(data, 'DIGITAL_POT', index, f'digitalPot{index}'))
                        label.setFont(QFont('Arial', 10))
                except AttributeError:
                    print('!!! POT not enough slider !!!')
            if 'DAC_POT' in data:
                try:
                    for index in range(8):
                        label = getattr(state.SetDacValue, f'labelDac{index}')
                        label.setText(box_mark_name(data, 'DAC_POT', index, f'Table{index}'))
                        label.setFont(QFont('Arial', 10))
                except AttributeError:
                    print('!!! DAC not enough slider !!!')
            for section, label_name, default, count in (('READ_ADC', 'labelADC', 'ADC', 4),
                                                        ('SET_VOLTAGE', 'labelSetVoltage', 'VOLTAGE', 4)):
                if section in data:
                    for index in range(count):
                        label = getattr(self, f'{label_name}{index}')
                        label.setText(box_mark_name(data, section, index, f'{default}{index}'))
                        label.setFont(QFont('Arial', 10))
            for section, label_name in (('READ_PWM1', 'labelPwm1_'), ('READ_PWM2', 'labelPwm2_'),
                                        ('SET_PWM1', 'labelSetPwm1_'), ('SET_PWM2', 'labelSetPwm2_')):
                if section in data:
                    for index in range(2):
                        label = getattr(self, f'{label_name}{index}')
                        label.setText(box_mark_name(data, section, index, label.text()))
                        label.setFont(QFont('Arial', 10))
            for section, label_name in (('SET_FREQ', 'labelSetPwm3_0'), ('SET_DUTY', 'labelSetPwm3_1')):
                if section in data:
                    label = getattr(self, label_name)
                    label.setText(data[section])
                    label.setFont(QFont('Arial', 10))
            for auto_index in range(1, 5):
                params = data.get(f'AUTO{auto_index}')
                if params:
                    setattr(self, f'param_auto{auto_index}', params)
                    button = getattr(self, f'AUTO{auto_index}')
                    button.setText(params[0])
                    button.setFont(QFont('Arial', 10))
                    button.setEnabled(len(params) >= 4 and params[1].isdigit() and params[2].isdigit())
            self.apply_box_mark_labels(data.get('LABELS', {}))
            self.update_digital_pot_visibility()  # shows only the inputs/outputs/sliders with a name
        except (IndexError, ValueError):
            x = datetime.datetime.now()
            dateAndTime = x.strftime("%c")
            with open('check_error.txt', 'a') as f:
                f.write(f'{state.errorNumber}{dateAndTime}{state.errorNumber}\n')
                f.write('!!!Box marks file is not valid!!!\n')
                f.write('Solution:\n')
                f.write(f'-- Check data/boxMarks/{BOXMARKS}.json file and do as instructed(check readMe.txt file) \n')
                f.write(f'{state.errorNumber*2}\n')
                f.write(traceback.format_exc())
                f.write(f'{state.errorNumber*2}\n')
        except:
            with open('check_error.txt', 'a') as f:
                f.write(traceback.format_exc())

    def buttonHusaModel(self):
        """
        - show screen husa if box is connected
        - if box is not connected show massage error
        """
        if self.index_refreshing >= 1:
            if (self.index_extras[0] % 2) == 0:
                self.ButtonHusaModel.setStyleSheet(ButtonStyleOn2)
                state.HusaModelWindow.show()
            else: 
                self.ButtonHusaModel.setStyleSheet(ButtonStyleOff2)
                state.HusaModelWindow.close()
        else:
            self.warningMessageAddFunction.setStyleSheet("color: red")
            self.warningMessageAddFunction.setText("!!! CONNECT DIGITAL BOX !!!") 
            self.ButtonHusaModel.setStyleSheet(ButtonStyleOff2)
        self.index_extras[0] +=1
        if self.index_extras[0] >=2:
            self.index_extras[0] =0

    def updateGui(self):
        """Check GitHub for updates and update application."""
        from .simple_update import check_github_updates
        check_github_updates(self, current_version="5.6.0")

    def perform_github_update(self, update_info: dict):
        """Download and apply update from GitHub (packaged exe), or git pull (source installation, e.g. Linux)."""
        from .simple_update import DownloadUpdateThread
        from PyQt6.QtWidgets import QProgressDialog
        from PyQt6.QtCore import Qt

        if not getattr(sys, "frozen", False):
            self.perform_source_update(update_info)
            return

        download_url = update_info.get("download_url")
        installer_url = update_info.get("installer_url")
        if not download_url and not installer_url:
            QMessageBox.warning(self, "Error", "No download URL found")
            return

        if not download_url and QMessageBox.question(
            self, "Installer update",
            "This update uses an installer that may overwrite configuration files. "
            "Back up your settings before continuing.\n\nContinue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return

        exe_path = Path(sys.executable)
        self._update_progress = QProgressDialog("Downloading update...", None, 0, 0, self)
        self._update_progress.setWindowModality(Qt.WindowModality.WindowModal)
        self._update_progress.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self._update_progress.setMinimumDuration(0)
        self._update_progress.show()
        self._update_download_thread = DownloadUpdateThread(download_url, installer_url, exe_path)
        self._update_download_thread.progress.connect(self._github_update_progress)
        self._update_download_thread.finished.connect(
            lambda: self._github_update_finished(self._update_download_thread.success, bool(download_url), exe_path)
        )
        self._update_download_thread.start()

    def perform_source_update(self, update_info: dict):
        """Source installation (Linux / Raspberry Pi, or Python on Windows): git pull and restart."""
        from .simple_update import GitUpdateThread
        from PyQt6.QtWidgets import QProgressDialog
        from .paths import PROJECT_ROOT

        if QMessageBox.question(
            self, "Update",
            "This is the source installation (not the packaged exe), so the update is done with 'git pull' in\n"
            f"{PROJECT_ROOT}\n\nYour settings and measurements are not touched. If Python packages changed, "
            "run 'pip install -r requirements.txt' afterwards.\n\nUpdate now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self._update_progress = QProgressDialog("Updating (git pull)...", None, 0, 0, self)
        self._update_progress.setWindowModality(Qt.WindowModality.WindowModal)
        self._update_progress.setMinimumDuration(0)
        self._update_progress.show()
        self._update_download_thread = GitUpdateThread(PROJECT_ROOT)
        self._update_download_thread.finished.connect(self._source_update_finished)
        self._update_download_thread.start()

    def _source_update_finished(self):
        from .simple_update import restart_source_application
        from .paths import PROJECT_ROOT

        thread = self._update_download_thread
        self._update_progress.close()
        if not thread.success:
            QMessageBox.critical(self, "Update Failed", thread.message)
            return
        if QMessageBox.question(
            self, "Update installed", f"{thread.message}\n\nRestart the application now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            restart_source_application(PROJECT_ROOT)
        except OSError as error:
            QMessageBox.critical(self, "Update", f"Updated, but the restart failed:\n{error}\nStart it manually.")
            return
        self.indexUpdate = 1
        state.mainWindow.close()
        from PyQt6.QtWidgets import QApplication
        QApplication.quit()

    def _github_update_progress(self, downloaded, total):
        if total:
            self._update_progress.setRange(0, 100)
            self._update_progress.setValue(min(99, downloaded * 100 // total))
            self._update_progress.setLabelText(
                f"Downloading update... {downloaded // (1024 * 1024)} / {total // (1024 * 1024)} MiB"
            )

    def _github_update_finished(self, success, portable, exe_path):
        from .simple_update import schedule_update_restart

        self._update_progress.close()
        if not success:
            QMessageBox.critical(self, "Update Failed", "Could not download update")
            return

        try:
            installer = None if portable else exe_path.parent / ".update_installer.exe"
            schedule_update_restart(exe_path, installer)
        except Exception as error:
            QMessageBox.critical(self, "Update Failed", f"Could not schedule the update restart:\n{error}")
            return

        self.indexUpdate = 1
        state.mainWindow.close()
        state.HusaModelWindow.close()
        state.deviceG800.close()
        state.PyroSetSystem.close()
        state.SetDacValue.close()
        state.PotTableSet.close()
        state.DacTableCreate.close()
        state.RunAutoTest.close()
        state.deviceBio24.close()

        from PyQt6.QtWidgets import QApplication
        QApplication.quit()

    def buttonG800(self):
        """
        - show screen G800 
        """
        if (self.index_extras[8] % 2) == 0:
            self.ButtonG800.setStyleSheet(ButtonStyleOn2)
            state.deviceG800.show()
        else: 
            self.ButtonG800.setStyleSheet(ButtonStyleOff2)
            state.deviceG800.close()
        self.index_extras[8] +=1
     
        if self.index_extras[8] >=2:
            self.index_extras[8] =0

    def buttonBio24(self):
        """
        - show screen Bio24 
        """
        if (self.index_extras[9] % 2) == 0:
            self.ButtonBIO24.setStyleSheet(ButtonStyleOn2)
            state.deviceBio24.show()
        else: 
            self.ButtonBIO24.setStyleSheet(ButtonStyleOff2)
            state.deviceBio24.close()
        self.index_extras[9] +=1
     
        if self.index_extras[9] >=2:
            self.index_extras[9] =0

    def closeScreenBio24(self):
        """
        close G800 close
        """
        self.index_extras[9] +=1
        self.ButtonBIO24.setStyleSheet(ButtonStyleOff2)

    def closeScreenG800(self):
        """
        close G800 close
        """
        self.index_extras[8] +=1
        self.ButtonG800.setStyleSheet(ButtonStyleOff2)

    def closeHusaScreen(self):
        """
        close husa screen
        """
        self.index_extras[0] +=1
        self.ButtonHusaModel.setStyleSheet(ButtonStyleOff2)

    def buttonStatusAutoTests(self):
        """
        show the status of the auto tests of all digital boxes (camera watcher) in a panel above the
        digital box; a second click hides it again
        """
        if self.watcher_panel.is_running():
            self.hide_watcher_panel()
            return
        try:
            self.watcher_panel.start()
        except Exception as error:  # e.g. OpenCV is not installed
            QMessageBox.warning(self, "STATUS AUTO TESTS", f"Watcher ni bilo mogoce zagnati.\n\n{error}")
            return
        self.ButtonStatusAutoTests.setStyleSheet(ButtonStyleOn2)
        self._resize_for_watcher_panel(self.watcher_panel.width(), show=True)

    def hide_watcher_panel(self):
        self.watcher_panel.stop()
        self.ButtonStatusAutoTests.setStyleSheet(ButtonStyleOff2)
        self._resize_for_watcher_panel(-self.watcher_panel.width(), show=False)

    def setup_watcher_panel(self):
        """The top bar (box version left, clock right) sits above the (scaled) digital box in the central area of
        the window, so it is always in the corners of the window. The STATUS AUTO TESTS panel stands right of the
        digital box (in the free space of a wide screen), so the digital box keeps its size when it is opened."""
        self.watcher_panel = WatcherPanel()
        self.watcher_panel.stopped.connect(self.hide_watcher_panel)
        self.top_bar = QWidget()
        self.top_bar.setFixedHeight(TOP_BAR_HEIGHT)
        bar = QHBoxLayout(self.top_bar)
        bar.setContentsMargins(10, 6, 10, 6)
        self.BOX_VERSION.setIndent(-1)
        self.BOX_VERSION.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.BOX_VERSION.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.date_and_time.setTextFormat(Qt.TextFormat.RichText)
        self.date_and_time.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.date_and_time.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.BOX_VERSION)
        bar.addStretch(1)
        bar.addWidget(self.date_and_time)
        body = QWidget()
        row = QHBoxLayout(body)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self.scaled_view, 1)
        row.addWidget(self.watcher_panel)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.top_bar)
        layout.addWidget(body, 1)
        self.setCentralWidget(container)
        self.clock_timer = QTimer(self)
        self.clock_timer.setInterval(1000)
        self.clock_timer.timeout.connect(self.update_clock)
        self.clock_timer.start()
        self.update_clock()

    def update_clock(self):
        """Big time and the date next to it in the top bar (always running, also without a connected box)."""
        now = QDateTime.currentDateTime()
        date = QLocale().toString(now.date(), "dddd, d. MMMM yyyy")
        self.date_and_time.setText(
            f'<span style="font-size:17pt; font-weight:600;">{now.toString("hh:mm:ss")}</span>'
            f'&nbsp;&nbsp;<span style="font-size:10pt; color:#94a3b8;">{date}</span>')

    def watcher_extra_height(self):
        """Height of the top bar (not part of the saved window size, which is the size of the digital box itself)."""
        return TOP_BAR_HEIGHT if getattr(self, "top_bar", None) is not None else 0

    def watcher_extra_width(self):
        """Width of the STATUS AUTO TESTS panel while it is shown (not part of the saved window size either)."""
        panel = getattr(self, "watcher_panel", None)
        return panel.width() if panel is not None and not panel.isHidden() else 0

    def _resize_for_watcher_panel(self, delta, show):
        """The window grows (shrinks) by the width of the panel, so the digital box keeps its size. On a small
        screen the window only grows as far as the screen allows and gets its old size back when the panel is
        hidden. A maximized window keeps its size: the digital box then uses the width it does not need anyway."""
        if show:
            self.watcher_panel.show()
        if not (self.isMaximized() or self.isFullScreen()):
            self._snapping = True
            if show:
                self._size_without_watcher = self.size()
                width = self.width() + delta
                screen = self.screen()
                if screen is not None:
                    frame = self.frameGeometry()
                    room = screen.availableGeometry().right() - frame.left() - (frame.width() - self.width())
                    width = min(width, room)
                self.resize(max(self.width(), width), self.height())
                self._size_with_watcher = self.size()
            elif getattr(self, "_size_with_watcher", None) == self.size() and getattr(self, "_size_without_watcher", None):
                self.resize(self._size_without_watcher)
            else:
                self.resize(max(1, self.width() + delta), self.height())
            self._snapping = False
        if not show:
            self.watcher_panel.hide()

    def closePyroScreen(self):
        """
        close pyro screen
        """
        self.index_extras[1] +=1

    def buttonDacSet(self):
        """
        show dac set screen
        """
        if (self.index_extras[2] % 2) == 0:
            
            self.ButtonDacSet.setStyleSheet(ButtonStyleOn2)
            state.SetDacValue.show()
        else:
            self.ButtonDacSet.setStyleSheet(ButtonStyleOff2)
            state.SetDacValue.close()
            
        self.index_extras[2] +=1
        if self.index_extras[2] >=2:
            self.index_extras[2] =0

    def closeDacScreen(self):
        """
        close dac screen
        """
        self.index_extras[2] +=1
        self.ButtonDacSet.setStyleSheet(ButtonStyleOff2)

    def husaAutoSetModule(self,model_set):
        """
        avto set PB and LB model
        """
        with self._box_operation('HUSA MODEL'):
            sleep(1)
            model_PB,model_LB=select_model(self,model_set)
            sleep(0.2)
            self.box.main = 0
            self.index_on_off = 0
            sleep(3)
            self.box.main = 1
            self.index_on_off = 1
            sleep(1)
        return model_PB,model_LB

    def husaSetLBModule(self,LB_model_set):
        """
        set LB model
        
        """
        with self._box_operation('HUSA LB MODEL'):
            sleep(1)
            select_model_LB(self,LB_model_set)
            sleep(0.2)
            self.box.main = 0
            self.index_on_off = 0
            sleep(3)
            self.box.main = 1
            self.index_on_off = 1
            sleep(1)

    def pyroSetSystem(self,system):
        """
        select system with digital output
        """
        with self._box_operation('PYRO SYSTEM'):
            sleep(1)
            select_system(self,system)
            sleep(1)

    @contextmanager
    def _box_operation(self, name):
        """
        A long operation on the box (the main timer is paused while it runs).
        The pause is always released, also when the box fails halfway; the pauses are
        interruptible, so the window stays alive and the connection check keeps running.
        """
        if self.box is None or self.index_refreshing < 1:
            self.warningMessageAddFunction.setStyleSheet("color: red")
            self.warningMessageAddFunction.setText("!!! CONNECT DIGITAL BOX !!!")
            raise ConnectionError('box is not connected')
        if self.box_busy:
            raise ConnectionError(f'{name}: another operation is still running')
        self.box_busy = True
        try:
            yield
        except Exception as error:
            self.warningMessageAddFunction.setStyleSheet("color: red")
            self.warningMessageAddFunction.setText(f"!!! {name} FAILED: {error} !!!")
            raise
        finally:
            self.box_busy = False

    def buttonSetPot(self):
        """
        - show screen set pot if box is connected
        - show error message if box is not connected
        - stop the timer
        """
        
        if self.index_refreshing >= 1:
            if (self.index_extras[3] % 2) == 0:
                self.labelTableOpenError.setText("!!! CREATE POT TABLE IS OPEN. GUI STOPPED!!!")
                self.labelTableOpenError.setVisible(True)
                self.ButtonSetPot.setStyleSheet(ButtonStyleOn2)
                state.PotTableSet.show()
                self.DIGITAL_BOX_MAIN.stop()
                self.DIGITAL_BOX_MAIN.setInterval(1000)
                self.ReadSetPotDac.start()
                
            else: 
                self.labelTableOpenError.setVisible(False)
                self.ButtonSetPot.setStyleSheet(ButtonStyleOff2)
                state.PotTableSet.close()
                self.ReadSetPotDac.stop()
                self.DIGITAL_BOX_MAIN.start()
        else:
            self.warningMessagePot.setVisible(True)
            self.warningMessagePot.setText("!!! CONNECT DIGITAL BOX !!!") 
            self.ButtonSetPot.setStyleSheet(ButtonStyleOff2)
            
        self.index_extras[3] +=1
        if self.index_extras[3] >=2:
            self.index_extras[3] =0

    def closePotTable(self):
        """
        close screen pot table and start the timer
        """
        self.index_extras[3] +=1
        self.ButtonSetPot.setStyleSheet(ButtonStyleOff2)
        self.ReadSetPotDac.stop()
        if self.index_refreshing >= 1:  # the box can be lost while the table is open
            self.DIGITAL_BOX_MAIN.start()
        self.labelTableOpenError.setVisible(False)

    def buttonSetDac(self):
        """
        - if box is connected show dac table create
        - stop box timer(DIGITAL BOX MAIN) and start readSetPotDac timer
        - show error message if box is not connected
        """
        if self.index_refreshing >= 1:
            if (self.index_extras[4] % 2) == 0:
                self.labelTableOpenError.setText("!!! CREATE DAC TABLE IS OPEN. GUI STOPPED!!!")
                self.labelTableOpenError.setVisible(True)
                self.ButtonSetDac.setStyleSheet(ButtonStyleOn2)
                state.DacTableCreate.show()
                self.DIGITAL_BOX_MAIN.stop()
                self.DIGITAL_BOX_MAIN.setInterval(1000)
                self.ReadSetPotDac.start()
                
            else:
                self.labelTableOpenError.setVisible(False)
                self.ButtonSetDac.setStyleSheet(ButtonStyleOff2)
                state.DacTableCreate.close()
                self.ReadSetPotDac.stop()
                self.DIGITAL_BOX_MAIN.start()
        else:
            self.warningMessageDac.setVisible(True)
            self.warningMessageDac.setText("!!! CONNECT DIGITAL BOX !!!") 
            self.ButtonSetDac.setStyleSheet(ButtonStyleOff2)
                
        self.index_extras[4] +=1
        if self.index_extras[4] >=2:
            self.index_extras[4] =0

    def closeDacTable(self):
        """
        - close screen dac table 
        - stop readSetPotDac timer 
        - start main box timer(DIGITAL_BOX_MAIN)
        """
        self.index_extras[4] +=1
        self.ButtonSetDac.setStyleSheet(ButtonStyleOff2)
        self.ReadSetPotDac.stop()
        if self.index_refreshing >= 1:  # the box can be lost while the table is open
            self.DIGITAL_BOX_MAIN.start()
        self.labelTableOpenError.setVisible(False)

    def buttonAutomation(self):
   
        if self.index_extras[6]  == 0:
            self.SetEnvirement.setVisible(True)
            self.setEnvironmentText.setVisible(True)
        elif self.index_extras[6]  == 1:
            self.SetEnvirement.setVisible(False)
            self.setEnvironmentText.setVisible(False)
            if os.name == "nt":
                subprocess.Popen(f"conda activate {self.SetEnvirement.text()} && python -m tester.executables.test", shell=True)
            else:
                subprocess.Popen(["bash", "-ic", f"conda activate {shlex.quote(self.SetEnvirement.text())} && python -m tester.executables.test"])
            self.barOpenAutoTest.setVisible(True)
            for number in range(0,100,5):
                self.barOpenAutoTest.setValue(number)
                responsive_sleep(0.2)
            self.barOpenAutoTest.setVisible(False)
            self.ButtonAutomation.setStyleSheet(ButtonStyleOn2)
        else:
            self.ButtonAutomation.setStyleSheet(ButtonStyleOff2)
            #self.pQ.kill()
        self.index_extras[6] +=1
        if self.index_extras[6] >=3:
            self.index_extras[6] =0

    def buttonCreateAutoTest(self):
        if self.index_extras[7]  == 0:
            self.ButtonCreateAutoTest.setStyleSheet(ButtonStyleOn2)
            state.RunAutoTest.show()
        else:
            self.ButtonCreateAutoTest.setStyleSheet(ButtonStyleOff2)
            state.RunAutoTest.close()
        self.index_extras[7] +=1
        if self.index_extras[7] >=2:
            self.index_extras[7] =0

    def closeRunAutoTest(self):
        """
        - close screen closeRunAutoTest
        """
        self.index_extras[6] +=1
        self.ButtonCreateAutoTest.setStyleSheet(ButtonStyleOff2)

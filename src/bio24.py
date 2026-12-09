import datetime
import os
import traceback
from pathlib import Path
from .responsive import call_responsive, quiet, Cancelled
from .responsive import responsive_sleep as sleep  # a pause which does not freeze the window
import openpyxl
from PyQt6 import QtGui
from PyQt6.QtWidgets import QMainWindow
from PyQt6.uic import loadUi
from DigitalBox.Connection import BIO24
from DigitalBox.ElementsConnect import DeviceConnection
from PyQt6.QtCore import QThread
from PyQt6.QtCore import QDateTime, QThreadPool, QTimer
from PyQt6.QtGui import QFont
from . import state
from .paths import DATA_SAVE, IMAGE_PATH_OTHER, QT_DESIGNER
from .scaling import make_scalable
from .styles import ButtonStyleOff2, ButtonStyleOn, ButtonStyleWhite, InputStyleOff, InputStyleOn
from .discovery import NetworkScanner
from .workers import Worker
from .devices import listDeviceConnection, serial_port_name
from .helpers import dataFile, listLanguageCraft, listVariantElements

CONNECT_TIMEOUT = 10           # seconds to open the serial port (a stuck driver must not freeze the window)
ELEMENTS_CONNECT_TIMEOUT = 45  # seconds for the WiFi connection to the Elements device (it retries inside)
ELEMENTS_COMMAND_TIMEOUT = 30  # seconds for one command of the Elements device (it resends and reopens inside)
RELAY_FAILURE_LIMIT = 10       # consecutive empty relay answers (about 4 s) after which the device counts as lost


class DeviceBio24(QMainWindow):
    def __init__(self):
        super().__init__()
        ########################## SCREEN PATH CONVERT #############################
        self.connected = 0
        self.connectedElements = 0
        self._relay_failures = 0
        self._device_busy = False
        self.counter = 0
        self.refreshSaving = 1000
        DacTable = QT_DESIGNER / 'Bio24.ui'
        loadUi(str(DacTable), self)
        self.setWindowTitle("BIO24")
        make_scalable(self, 750, 770)
        self.device_connect.setText('DEVICE CONNECT:')
        self.device_connect.setStyleSheet("color: gray")
        # Create a QTextCursor object
        self.label_errorSaveFile.setVisible(False)
        self.label_errorSaveFile.setFont(QFont('Arial', 12))
        self.label_errorSaveFile.setStyleSheet("color: red")
        self.DeviceConnect.textActivated.connect(self.deviceBox)
        self.DeviceConnect.setEditable(True)
        self.DeviceConnect.setStyleSheet(ButtonStyleWhite)
        self.DeviceConnect.addItems(listDeviceConnection())
        ############ change languages ########################
        self.time_lang_change = 1000
        self.lang_index = 0
        self.lang_max_index = 0
        self.setLanguage.textActivated.connect(self.setlanguage)
        self.setLanguage.setStyleSheet(ButtonStyleWhite)
        self.setLanguage.setEnabled(False)
        self.setLanguage.addItems(listLanguageCraft())
        self.reset_lang.pressed.connect(self.resetLang)
        self.reset_lang.setStyleSheet(ButtonStyleOff2)
        self.device_connect_lang.setText('DEVICE CONNECT:')
        self.device_connect_lang.setStyleSheet("color: gray")
        self.DeviceConnectLang.textActivated.connect(self.deviceBoxLang)
        self.DeviceConnectLang.setEditable(True)
        self.DeviceConnectLang.setStyleSheet(ButtonStyleWhite)
        self.DeviceConnectLang.addItems(listDeviceConnection())
        self.deviceDisconnect_lang.clicked.connect(self.disconnectAll_lang)
        self.deviceDisconnect_lang.setStyleSheet(ButtonStyleOff2)
        self.AutoLanguage = QTimer()
        self.AutoLanguage.timeout.connect(self.change_lang)  # 
        self.AutoLanguage.setInterval(state.MAIN_TIME_REFRESHING)
        self.buttonAutoThread = QThreadPool()
        self.checkBox_auto_lang.stateChanged.connect(self.doCheck)
        ###########################################
        self.deviceDisconnect.clicked.connect(self.disconnectAll)
        self.deviceDisconnect.setStyleSheet(ButtonStyleOff2)
        # EXCEL FILE
        self.ExcelFile.addItems(dataFile())
        ##################### SAVE DATA ##########################################
        self.ExcelFile.textActivated.connect(self.excelFile)
        self.ExcelFile.setEditable(True)
        self.ExcelFile.setStyleSheet(ButtonStyleWhite)
        self.indexButtonSave = 0
        self.index_refreshing = 0
        self.indexSaveData = 0
        self.indexButtonSave = 0
        self.repeatSaveData = 0
        self.indexBackup = 0
        self.savingBar.setVisible(False)
        self.backupSave.setVisible(False)
        self.backupSave.setStyleSheet("color: red")
        self.startStopSaving.clicked.connect(self.startStopSave)
        self.startStopSaving.setEnabled(False)
        self.startStopSaving.setStyleSheet(ButtonStyleOff2)
        self.refreshSaveData = QTimer()
        self.refreshSaveData.timeout.connect(self.savingData)  # 
        self.refreshSaveData.setInterval(state.MAIN_TIME_REFRESHING)
        self.iconSaveData = QtGui.QIcon()
        self.iconSaveData.addPixmap(QtGui.QPixmap(os.path.abspath(f'{IMAGE_PATH_OTHER}/SaveOn.png')))
        self.startStopSaving.setIcon(self.iconSaveData)
        self.timer_relay_state = QTimer()
        self.timer_relay_state.timeout.connect(self.check_relay_state)  # 
        self.timer_relay_state.setInterval(300)
        self.saveDataThread = QThreadPool()
        self.saveBarThread = QThread()
        ######################### Elements ################################        
        self.scan_thread = None
        self.scanner = None
        self._connecting_dev = None  # Elements device which is being connected
        self.worker = Worker()
        self.worker.stepIncreased.connect(self.SaveBarShow)
        self.worker.moveToThread(self.saveBarThread)
        self.saveBarThread.started.connect(self.worker.task)
        self.DeviceConnecteElements.textActivated.connect(self.connectElements)
        self.DeviceConnecteElements.setEditable(True)
        self.DeviceConnecteElements.setStyleSheet(ButtonStyleWhite)
        self.progress_label_IP.setText('Scenning')
        self.ip_search.clicked.connect(self.start_scan)
        self.ip_search.setStyleSheet(ButtonStyleOff2)
        self.reset_lang_elements.pressed.connect(self.resetLangElements)
        self.reset_lang_elements.setStyleSheet(ButtonStyleOff2)
        self.progress_label_IP.setVisible(False)
        self.setLanguageElemets.textActivated.connect(self.setlanguageElements)
        self.setLanguageElemets.setStyleSheet(ButtonStyleWhite)
        self.setLanguageElemets.setEnabled(False)
        self.setLanguageElemets.addItems(state.ALL_LANG_CRAFT)
        self.checkBox_auto_lang_Elements.stateChanged.connect(self.doCheckElements)
        #################lang timer
        self.AutoLanguageElements = QTimer()
        self.AutoLanguageElements.timeout.connect(self.change_lang_elements)  # 
        self.AutoLanguageElements.setInterval(state.MAIN_TIME_REFRESHING)
        ################ set variant ############
        self.setVariantElements.textActivated.connect(self.setVariant)
        self.setVariantElements.setStyleSheet(ButtonStyleWhite)
        self.setVariantElements.setEnabled(False)
        self.setVariantElements.addItems(listVariantElements())
        self.start_scan()
    def start_scan(self):
        ###########
        #self.device_connect_lang_2.setText('CONNECT TO DEVICE:')
        #self.device_connect_lang_2.setStyleSheet("color: green")
        self.cancel_elements_connect()
        self.progress_label_IP.setVisible(True)
        self.AutoLanguage.stop()
        self.DeviceConnecteElements.setEnabled(True)
        self.setLanguageElemets.setEnabled(False)
        self.setVariantElements.setEnabled(False)
        self.DeviceConnecteElements.setStyleSheet(ButtonStyleOff2)
        self.setLanguageElemets.setStyleSheet(ButtonStyleOff2)
        self.DeviceConnecteElements.clear()
        if self.connectedElements == 1:
            self.connectedElements = 0
            quiet(self.dev.disconnect)
        
        # clear combo but keep editable text if typed
        typed = self.DeviceConnecteElements.currentText()
        self.DeviceConnecteElements.clear()
        self.ip_search.setEnabled(False)
        if typed:
            self.DeviceConnecteElements.setEditText(typed)
        self.progress_label_IP.setText("Scanning network...")
        # create worker and thread
        self.scanner = NetworkScanner()
        self.scan_thread = QThread()
        self.scanner.moveToThread(self.scan_thread)
        self.scan_thread.started.connect(self.scanner.run)
        self.scanner.found.connect(self.add_ip)
        self.scanner.progress.connect(self.update_progress)
        self.scanner.finished.connect(self.scan_finished)
        self.scan_thread.start()
    def stop_scan(self):
        if self.scanner:
            self.scanner.stop()

    def cancel_elements_connect(self):
        """Ends the connecting to the Elements device which does not answer (the worker stops in the background)."""
        dev = self._connecting_dev
        if dev is not None:
            self._connecting_dev = None
            dev.abort()

    def add_ip(self, ip):
        # only add once
        if ip not in [self.DeviceConnecteElements.itemText(i) for i in range(self.DeviceConnecteElements.count())]:
            self.DeviceConnecteElements.addItem(ip)

    def update_progress(self, found, scanned):
        self.progress_label_IP.setText(f"Found: {found} — Scanned: {scanned}")

    def scan_finished(self):
        self.progress_label_IP.setText("Scan finished")
        self.ip_search.setEnabled(True)
        # cleanup thread
        if self.scan_thread:
            self.scan_thread.quit()
            self.scan_thread.wait()
            self.scan_thread = None
            self.scanner = None    
    
    def check_relay_state(self):
        """
        color relay state ON/OFF
        """
        relays = self.device.check_relay()
        if relays:
            self._relay_failures = 0
        else:
            # check_relay swallows the errors; a device which keeps being silent is lost (cable unplugged)
            self._relay_failures += 1
            if self._relay_failures >= RELAY_FAILURE_LIMIT:
                self._relay_failures = 0
                print('BIO24 does not answer, disconnecting')
                self.disconnectAll()
                self.device_connect.setText('DEVICE DISCONNECTED:')
                self.device_connect.setStyleSheet("color: red")
                return
        for index,state in enumerate(list(relays.values())):
            try:
                if state == 'ON':
                    getattr(self, f'RELAY_{index}').setStyleSheet(InputStyleOn)
                    state.change_input[index] = True

                elif state == '/':
                    getattr(self, f'RELAY_{index}').setStyleSheet(InputStyleOff)
                    state.change_input[index] = False       
            except Exception:
                print('error box')
                continue
    
    def deviceBox(self, CONNECTBOX):
        """
        - connect device BIO24
        - show warning message if device is disconnected
        """
        try:
            serial_port = serial_port_name(CONNECTBOX)
            if serial_port:
                self.device = call_responsive(BIO24, serial_port, baudrate=115200, timeout=CONNECT_TIMEOUT)
                call_responsive(self.device.connect, timeout=CONNECT_TIMEOUT)
                self.connected = 1
                sleep(1)
                self.device_connect.setText('CONNECT:')
                self.device_connect.setStyleSheet("color: green")
                self.DeviceConnect.setStyleSheet(ButtonStyleOn)
                self.DeviceConnect.setEnabled(False)
                self.timer_relay_state.start()
                self.index_refreshing = 1
            else:
                sleep(2)
                self.device_connect.setText('DEVICE DISCONNECTED:')
                self.device_connect.setStyleSheet("color: red")
                self.connected = 0
                quiet(self.device.disconnect)
                self.timer_relay_state.stop()
                self.index_refreshing = 0
        except:
            device = getattr(self, "device", None)
            if device is not None:
                quiet(device.disconnect)
            self.index_refreshing = 0
            self.timer_relay_state.stop()
            self.device_connect.setText('DEVICE DISCONNECTED:')
            self.device_connect.setStyleSheet("color: red")
            x = datetime.datetime.now()
            dateAndTime = x.strftime("%c")
            with open('check_error.txt', 'a') as f:
                f.write(f'{state.errorNumber}{dateAndTime}{state.errorNumber}\n')
                f.write('Device is not conncected \n')
                f.write('Solution:\n')
                f.write('-- Connenct to the correct comport !!!\n')
                f.write(f'{state.errorNumber*2}\n')
                f.write(traceback.format_exc())
                f.write(f'{state.errorNumber*2}\n')
            f.close()
    
    def deviceBoxLang(self, CONNECTBOX):
        """
        - connect device G800
        - show warning message if device is disconnected
        """
        try:
            serial_port = serial_port_name(CONNECTBOX)
            if serial_port:
                self.device = call_responsive(BIO24, serial_port, baudrate=921600, timeout=CONNECT_TIMEOUT)
                call_responsive(self.device.connect, timeout=CONNECT_TIMEOUT)
                self.connected = 1
                sleep(1)
                self.device_connect_lang.setText('CONNECT:')
                self.device_connect_lang.setStyleSheet("color: green")
                self.DeviceConnectLang.setStyleSheet(ButtonStyleOn)
                self.DeviceConnectLang.setEnabled(False)
                self.setLanguage.setEnabled(True)
            else:
                sleep(2)
                self.device_connect_lang.setText('DEVICE DISCONNECTED:')
                self.device_connect_lang.setStyleSheet("color: red")
                self.connected = 0
                quiet(self.device.disconnect)
        except Exception:
            device = getattr(self, "device", None)
            if device is not None:
                quiet(device.disconnect)
            self.device_connect_lang.setText('DEVICE DISCONNECTED:')
            self.device_connect_lang.setStyleSheet("color: red")
            x = datetime.datetime.now()
            dateAndTime = x.strftime("%c")
            with open('check_error.txt', 'a') as f:
                f.write(f'{state.errorNumber}{dateAndTime}{state.errorNumber}\n')
                f.write('Device is not conncected \n')
                f.write('Solution:\n')
                f.write('-- Connenct to the correct comport !!!\n')
                f.write(f'{state.errorNumber*2}\n')
                f.write(traceback.format_exc())
                f.write(f'{state.errorNumber*2}\n')
            f.close()
    
    def connectElements(self, CONNECTBOX):
        """
        - connect device G800
        - show warning message if device is disconnected
        """
        if self._connecting_dev is not None:
            return  # the device is already being connected (input is active while waiting)
        dev = None
        try:
            dev = DeviceConnection(method="wifi", host=f"{CONNECTBOX}", port=9005)
            self._connecting_dev = dev
            # input stays active: the refresh button (start_scan) cancels a connecting to a wrong ip
            call_responsive(dev.connect, timeout=ELEMENTS_CONNECT_TIMEOUT,
                            cancel=lambda: self._connecting_dev is not dev, allow_input=True)
            self._connecting_dev = None
            self.dev = dev
            self.progress_label_IP.setVisible(False)
            self.connectedElements = 1
            sleep(1)
            self.device_connect_lang_2.setText('CONNECT:')
            self.device_connect_lang_2.setStyleSheet("color: green")
            self.DeviceConnecteElements.setStyleSheet(ButtonStyleOn)
            self.DeviceConnecteElements.setEnabled(False)
            self.setLanguageElemets.setEnabled(True)
            self.setVariantElements.setEnabled(True)

        except Cancelled:
            if self.connectedElements == 0:
                self.device_connect_lang_2.setText('DEVICE CONNECT:')
                self.device_connect_lang_2.setStyleSheet("color: gray")

        except:
            if dev is not None:
                dev.abort()
                quiet(dev.disconnect)
            if self._connecting_dev is dev:
                self._connecting_dev = None
            self.connectedElements = 0
            self.device_connect_lang_2.setText('DEVICE DISCONNECTED:')
            self.device_connect_lang_2.setStyleSheet("color: red")
            x = datetime.datetime.now()
            dateAndTime = x.strftime("%c")
            with open('check_error.txt', 'a') as f:
                f.write(f'{state.errorNumber}{dateAndTime}{state.errorNumber}\n')
                f.write('Device is not conncected \n')
                f.write('Solution:\n')
                f.write('-- Connenct to the correct ip address !!!\n')
                f.write(f'{state.errorNumber*2}\n')
                f.write(traceback.format_exc())
                f.write(f'{state.errorNumber*2}\n')
            f.close()
    
    def _device_call(self, label, function, *args, timeout=CONNECT_TIMEOUT):
        """
        Send a command to the device without freezing the window.
        A failed command stops the automatic language changes and marks the device as disconnected.
        A command is skipped while the previous one is still running (the timers keep ticking meanwhile).
        """
        if self._device_busy:
            return None
        self._device_busy = True
        try:
            return call_responsive(function, *args, timeout=timeout)
        except Exception as error:
            print(f"Device does not answer: {error}")
            self.AutoLanguage.stop()
            self.AutoLanguageElements.stop()
            label.setText('DEVICE DISCONNECTED:')
            label.setStyleSheet("color: red")
            return None
        finally:
            self._device_busy = False

    def resetLang(self):
        self.setLanguage.clear()
        self.setLanguage.addItems(listLanguageCraft())
    
    def resetLangElements(self):
        self.setLanguageElemets.clear()
        self.setLanguageElemets.addItems(listLanguageCraft())
    
    def setlanguage(self,lang):
        self.device.change_language_craft(self.setLanguage.currentIndex())
        self.setLanguage.setStyleSheet(ButtonStyleOn)
    
    def setlanguageElements(self):
        #print(self.setLanguageElemets.currentIndex())
        self._device_call(self.device_connect_lang_2, self.dev.setLanguages, self.setLanguageElemets.currentIndex(),
                          timeout=ELEMENTS_COMMAND_TIMEOUT)
        self.setLanguageElemets.setStyleSheet(ButtonStyleOn)
    
    def setVariant(self):
        #print(self.setVariantElements.currentIndex())
        self._device_call(self.device_connect_lang_2, self.dev.setModel, self.setVariantElements.currentIndex(),
                          timeout=ELEMENTS_COMMAND_TIMEOUT)
        self.setVariantElements.setStyleSheet(ButtonStyleOn)
    
    def doCheck(self):
        if self.checkBox_auto_lang.isChecked():
            # Checkbox is checked
            self.lang_max_index = max([index for index,i in enumerate(state.ALL_LANG_CRAFT)])
            self.AutoLanguage.start()
        else:
            self.AutoLanguage.stop()
    
    def doCheckElements(self):
        if self.checkBox_auto_lang_Elements.isChecked():
            # Checkbox is checked
            self.lang_max_index = max([index for index,i in enumerate(state.ALL_LANG_CRAFT)])
            self.AutoLanguageElements.start()
        else:
            self.AutoLanguageElements.stop()
    
    def reset(self):
        self.device.disconnect()
        self.device.connect()
        
    def change_lang(self):
        self.setLanguage.clear()
        if self.lang_index == self.lang_max_index+1:
            self.lang_index = 0
        if self.time_lang_change != self.change_language_time.value():
            self.time_lang_change = self.change_language_time.value()
            self.AutoLanguage.setInterval(int(self.change_language_time.value()*1000))
        self._device_call(self.device_connect_lang, self.device.change_language_craft, self.lang_index)
        lang_name =''.join([i for index,i in enumerate(state.ALL_LANG_CRAFT) if index == self.lang_index])
        self.setLanguage.addItem(lang_name)
        self.lang_index += 1
    def change_lang_elements(self):
        self.setLanguageElemets.clear()
        if self.lang_index == self.lang_max_index+1:
            self.lang_index = 0
        if self.time_lang_change != self.change_language_time_Elements.value():
            self.time_lang_change = self.change_language_time_Elements.value()
            self.AutoLanguageElements.setInterval(int(self.change_language_time_Elements.value()*1000))
        self._device_call(self.device_connect_lang_2, self.dev.setLanguages, self.lang_index,
                          timeout=ELEMENTS_COMMAND_TIMEOUT)
        lang_name =''.join([i for index,i in enumerate(state.ALL_LANG_CRAFT) if index == self.lang_index])
        self.setLanguageElemets.addItem(lang_name)
        self.lang_index += 1
    def setlanguage(self,lang):
        self._device_call(self.device_connect_lang, self.device.change_language_craft, self.setLanguage.currentIndex())
        self.setLanguage.setStyleSheet(ButtonStyleOn)
        
    def disconnectAll_lang(self):
        self.AutoLanguage.stop()
        self.setLanguage.clear()
        self.setLanguage.addItems(listLanguageCraft())
        sleep(1)
        self.device_connect_lang.setText('DEVICE CONNECT:')
        self.device_connect_lang.setStyleSheet("color: gray")
        self.DeviceConnectLang.setEnabled(True)
        self.setLanguage.setEnabled(False)
        self.DeviceConnectLang.setStyleSheet(ButtonStyleOff2)
        self.setLanguage.setStyleSheet(ButtonStyleOff2)
        self.DeviceConnectLang.clear()
        self.DeviceConnectLang.addItems(listDeviceConnection())
        if self.connected == 1:
            self.connected = 0
            quiet(self.device.disconnect)
       
    def disconnectAll(self):
        """
        -disconnect device with button
        """
        self.device_connect.setText('DEVICE CONNECT:')
        self.device_connect.setStyleSheet("color: gray")
        self.DeviceConnect.setEnabled(True)
        self.DeviceConnect.setStyleSheet(ButtonStyleOff2)
        self.DeviceConnect.clear()
        for index in range(21):
            getattr(self, f'RELAY_{index}').setStyleSheet(InputStyleOff)
        self.DeviceConnect.addItems(listDeviceConnection())
        if self.connected == 1:
            self.connected = 0
            quiet(self.device.disconnect)
            self.index_refreshing = 0
            self.timer_relay_state.stop()
    #EXCEL
    def excelFile(self,file_name):
        """
        - save relay name parameters first column
        """
        try:
            self.fileName = file_name
            if self.index_refreshing >= 1:
                if self.repeatSaveData == 0:
                    self.indexButtonSave += 1
                self.indexSaveData = 0
                self.wb = openpyxl.Workbook()     
                self.sheet = self.wb.active
                sheetNames = []
                columnName = self.sheet.cell(row = 1, column = 1) 
                columnName.value = 'date'
                columnName = self.sheet.cell(row = 1, column = 2) 
                columnName.value = 'time'
                sheetNames.extend(list(self.device.check_relay().keys()))
                for index, name in enumerate(sheetNames):
                    columnName = self.sheet.cell(row = 1, column = index+3) 
                    columnName.value = name
                if  self.indexButtonSave == 1:
                    self.ExcelFile.setStyleSheet(ButtonStyleOn)
                    self.startStopSaving.setEnabled(True)
                    self.startStopSaving.setIcon(self.iconSaveData)
                    self.refreshSaveData.start()
                    sleep(2)
                else:
                    self.ExcelFile.setStyleSheet(ButtonStyleWhite)
                    self.refreshSaveData.stop()
                    self.iconSaveData.addPixmap(QtGui.QPixmap(os.path.abspath(f'{IMAGE_PATH_OTHER}/SaveOff.png')))
                    self.startStopSaving.setIcon(self.iconSaveData)
            else:
                self.label_errorSaveFile.setVisible(True)
                self.label_saveFile.setVisible(False)
                self.label_errorSaveFile.setText("!!! DEVICE IS NOT CONNECTED !!!")
            
            if self.indexButtonSave >=2:
                self.indexButtonSave =0
        
        except PermissionError:
            self.label_errorSaveFile.setVisible(True)
            self.label_saveFile.setVisible(False)
            self.label_errorSaveFile.setText(f"!!! Excel file {self.fileName} is open. Close and try again !!!")
          
    def savingData(self):
        """
        - save data to excel file
        - if refreshing is 1s create new file every 24ur
        """
        if(self.indexSaveData % 2) == 0:
                self.iconSaveData.addPixmap(QtGui.QPixmap(os.path.abspath(f'{IMAGE_PATH_OTHER}/SaveOn.png')))
                self.startStopSaving.setIcon(self.iconSaveData)
                #self.startStopSaving.setStyleSheet(ButtonStyleOn2)
        else:
            self.iconSaveData.addPixmap(QtGui.QPixmap(os.path.abspath(f'{IMAGE_PATH_OTHER}/SaveOn1.png')))
            self.startStopSaving.setIcon(self.iconSaveData)
            #self.startStopSaving.setStyleSheet(ButtonStyleOff2)
        self.time=QDateTime.currentDateTime()
        if self.indexSaveData == 86400:  ### saving data to file 24h if refreshing is 1s
            self.refreshSaveData.stop()
            sleep(1)
            self.repeatSaveData += 1
            self.saveDataThread.start(self.saveToCsv)
            self.savingBar.setVisible(True)
            self.backupSave.setVisible(True)
            self.saveBarThread.start()
            self.timeSave =self.indexSaveData * 0.001
            if (self.timeSave) < 1:
                self.worker.setValue(2)
            else:
                self.worker.setValue(self.timeSave)
            sleep(5)
            self.refreshSaveData.start()
          
        if self.indexSaveData > 86480:
            self.saveBarThread.terminate()
            self.indexSaveData = 0
            self.excelFile(self.fileName)
        allParameters = []
        self.label_saveFile.setVisible(True)
        if self.refreshSaving != self.excelRefresh.value():
            self.refreshSaveData.setInterval(int(self.excelRefresh.value()*1000))
            #self.refreshSaveData.setInterval(int(self.excelRefresh.value()*1)) # Test
            self.refreshSaving = self.excelRefresh.value()

        if list(self.device.check_relay().values()) != []: # do not save if list is empty
            allParameters.extend([1 if s == 'ON' else 0 for s in list(self.device.check_relay().values())])
        
            RowName = self.sheet.cell(row = self.indexSaveData+2, column = 1) 
            RowName.value = self.time.toString('dd-MM-yyyy')
            RowName = self.sheet.cell(row = self.indexSaveData+2, column = 2) 
            RowName.value = self.time.toString('hh:mm:ss')
            for index, name in enumerate(allParameters):
                RowName = self.sheet.cell(row = self.indexSaveData+2, column = index+3)
                RowName.value=name

            self.indexSaveData += 1
        #print(self.indexSaveData)
    
    def saveToCsv(self):
        """
        - sava to .csv file
        """
        try: 
            self.startStopSaving.setEnabled(False)
            if self.repeatSaveData == 0 and self.indexBackup == 0: 
                self.wb.save(f"{DATA_SAVE}/{self.fileName}.csv")
            elif self.indexBackup == 1:
                self.wb.save(f"{DATA_SAVE}/{self.fileName}_backup.csv")
                self.indexBackup = 0
            else:
                self.wb.save(f"{DATA_SAVE}/{self.fileName}_{self.repeatSaveData}.csv")
            sleep(self.timeSave/10)
            self.startStopSaving.setEnabled(True)
            self.savingBar.setVisible(False)
            self.backupSave.setVisible(False)
           
        except PermissionError:
            self.indexButtonSave = 0
            self.startStopSaving.setEnabled(True)
            self.label_errorSaveFile.setVisible(True)
            self.label_saveFile.setVisible(False)
            self.savingBar.setVisible(False)
            self.backupSave.setVisible(False)
            self.label_errorSaveFile.setText(f"!!! Excel file {self.fileName} is open. Close and try again !!!")
        
        except AttributeError:
            self.indexButtonSave = 0
            self.startStopSaving.setEnabled(True)
            self.label_errorSaveFile.setVisible(True)
            self.label_saveFile.setVisible(False)
            self.savingBar.setVisible(False)
            self.backupSave.setVisible(False)
            self.label_errorSaveFile.setText("!!! File not saved. Write file name and press enter !!!")
            print(traceback.print_exc())
    
    def startStopSave(self):
        """
        - start or stop saving parameters to excel
        """
        #print("file name",self.fileName)
        if self.index_refreshing >= 1:
            self.label_errorSaveFile.setVisible(False)
            self.indexButtonSave +=1
            if  self.indexButtonSave == 1:
                self.savingBar.setVisible(False)
                self.ExcelFile.setStyleSheet(ButtonStyleOn)
                self.refreshSaveData.start()
                self.saveBarThread.terminate()
            else:
                self.repeatSaveData = 0
                self.ExcelFile.setStyleSheet(ButtonStyleWhite)
                self.refreshSaveData.stop()
                sleep(1)
                self.iconSaveData.addPixmap(QtGui.QPixmap(os.path.abspath(f'{IMAGE_PATH_OTHER}/SaveOff.png')))
                self.startStopSaving.setIcon(self.iconSaveData)
                self.saveDataThread.start(self.saveToCsv)
                self.timeSave =self.indexSaveData * 0.001     # calculation saving time
                if self.indexSaveData > 3000:
                    self.savingBar.setVisible(True)
                    self.backupSave.setVisible(True)
                    self.saveBarThread.start()
                    if (self.timeSave) < 1:
                        self.worker.setValue(2)
                    else:
                        self.worker.setValue(self.timeSave)
               
        if self.indexButtonSave >=2:
            self.indexButtonSave =0
    
    def SaveBarShow(self,value):
        """
        - calculate have long saving bar showed
        """
        if self.timeSave < 1:
            self.savingBar.setValue(100)  
        else:
            self.savingBar.setValue(int(value*(100/self.timeSave)))
            if int(value*(100/self.timeSave)) > 100:
                 self.savingBar.setValue(100)

    def closeEvent(self, event):
        """
        - close BIO24
        """
        self.cancel_elements_connect()
        state.mainWindow.closeScreenBio24()
        self.disconnectAll()
        if hasattr(self, "dev") and self.dev is not None:
            try:
                self.dev.disconnect()
            except Exception as e:
                print("Error disconnecting device:", e)

        # Continue closing the window
        event.accept()

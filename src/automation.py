import os
from pathlib import Path
from PyQt6.QtWidgets import QMainWindow, QPlainTextEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QTreeWidgetItemIterator
from PyQt6.uic import loadUi
from DigitalBox.Connection import data
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QPushButton
from PyQt6.QtCore import QProcess, QThreadPool
from . import state
from .paths import AUTO_TEST_PATH, QT_DESIGNER
from .scaling import make_scalable
from .styles import ButtonStyleOff, ButtonStyleOff2, MainScreenStyle


def _list_test_dirs():
    """Departments with tests; a missing folder gives an empty list instead of a crash on start."""
    try:
        return [name for name in os.listdir(AUTO_TEST_PATH)
                if os.path.isdir(os.path.join(AUTO_TEST_PATH, name))]
    except OSError as error:
        print(f'auto test folder is not readable: {error}')
        return []


def _decode(data):
    return bytes(data).decode('utf8', errors='replace')


class CreateAutoTest(QMainWindow):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.Dict = {}
        self.DictRunTest ={}
        # to store files in a list
        self.listDirectory = []
        self.dir_list = _list_test_dirs()
        self.dir_list.insert(0,'')
        self.fileType = ".py"
        self.index = 0
        self.pQ = None
        self.all_processes = []
        self.setWindowTitle('AUTO TEST')
        self.setGeometry(100, 100, 900, 900)
        self.setStyleSheet(MainScreenStyle)
        # tree
        self.tree = QTreeWidget(self)
        self.tree.setGeometry(10, 50, 300, 300)
        self.tree.setStyleSheet(MainScreenStyle)
        self.tree.setHidden(False)
        self.tree.setHeaderLabels(['click refresh to expand test'])
        
        self.refreshButton = QPushButton('refresh', self)
        self.refreshButton.move(0,10)
        self.refreshButton.setStyleSheet(ButtonStyleOff)
           # connect button to function on_click
        self.refreshButton.clicked.connect(self.test_refresh)
        
        self.runButton = QPushButton('run tests', self)
        self.runButton.move(110,10)
        self.runButton.setStyleSheet(ButtonStyleOff)
           # connect button to function on_click
        self.runButton.clicked.connect(self.runTest)
        
        self.Button = QPushButton('test', self)
        self.Button.move(250,10)
        self.Button.setStyleSheet(ButtonStyleOff)
           # connect button to function on_click
        self.Button.clicked.connect(self.testButton)
        
        self.text = QPlainTextEdit(self)
        self.text.move(10,350)
        self.text.resize(300,100)
        #self.text.setReadOnly(True)
        
        self.thread_run_test = QThreadPool()
     
        #self.progress = QProgressBar(self)
        #self.progress.move(10,450)
        #self.progress.setRange(0, 100)
    def closeEvent(self, event):
        """
        - close dac table
        """
        state.mainWindow.closeRunAutoTest()    
    def testButton(self):
        # Kill all child processes
        for child in self.all_processes:
            child.kill()
            #self.pQ.kill()
    
    def test_refresh(self):
        self.Dict.clear()
        self.DictRunTest.clear()
        self.listDirectory.clear()
        #self.testButton()
        self.tree.clear()
        self.tree.setHidden(False)
        self.tree.setHeaderLabels(["automation test"])
        for index,(root, dirs, file) in enumerate(os.walk(AUTO_TEST_PATH)):
            testFile= file.copy()
            testFile.sort(reverse=True)
            for f in file:
                if self.fileType in f:
                    if index == 0:
                        continue
                    if (self.dir_list[index].find(".") == -1):
                        self.Dict[self.dir_list[index]] = file
                        self.DictRunTest[self.dir_list[index]] = testFile
                    
        for department in self.dir_list[1:]:
            self.parent = QTreeWidgetItem(self.tree)
            if (department.find(".") == -1):
                self.parent.setExpanded(False)
                self.parent.setText(0,department)
                self.parent.setFlags(self.parent.flags() | Qt.ItemFlag.ItemIsAutoTristate | Qt.ItemFlag.ItemIsUserCheckable)
                self.listDirectory.append(department)
                self.listDirectory.sort()
                try:
                    for self.index_child ,employee in enumerate(self.Dict[department]):
                        self.child = QTreeWidgetItem(self.parent)
                        self.child.setFlags(self.child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        self.child.setText(0, employee)
                        self.child.setCheckState(0, Qt.CheckState.Unchecked)
                except KeyError:
                    continue
        # place the tree on the main window
        #self.setCentralWidget(self.tree)
      
        self.show()
    
    
    def runTest(self):
        self.text.clear()
        self.tree.setEnabled(False)
        self.refreshButton.setEnabled(False)
        self.runAllTest()
        #self.thread_run_test.start(self.runAllTest)
    
    def runAllTest(self):
        self.listScript =[]
        self.all_processes = []
        for index in range(len(self.listDirectory)):
            iterator = QTreeWidgetItemIterator(self.tree,QTreeWidgetItemIterator.IteratorFlag.Checked)
            while iterator.value():
                self.item = iterator.value()
                res = any(self.item.text(0) in ele for ele in self.DictRunTest.get(self.listDirectory[index], []))
                if self.fileType in self.item.text(0): 
                    if res is True:
                        print('!!!!!!!!!!!!!!!!!!!!!!!!!!!!!',self.item.text(0)) 
                        #self.pQ = QProcess(self)
                        #self.pQ.readyReadStandardOutput.connect(self.handle_stdout)
                        #self.pQ.readyReadStandardError.connect(self.handle_stderr)
                        #self.pQ.stateChanged.connect(self.handle_state)
                        #self.pQ.start("python",[f'allTest/{listDirectory[index]}/{self.item.text(0)}'])
                        #self.pQ.waitForFinished()
                        pathTest = f'{os.path.dirname(AUTO_TEST_PATH)}/{os.path.basename(AUTO_TEST_PATH)}/{self.listDirectory[index]}/{self.item.text(0)}'
                        self.listScript.append(pathTest)
                        #self.all_processes.append(self.pQ)
                        #self.all_processes.sort(reverse=True)
                iterator += 1
        for script in self.listScript:
            self.pQ = QProcess(self)
            self.pQ.readyReadStandardOutput.connect(self.handle_stdout)
            self.pQ.readyReadStandardError.connect(self.handle_stderr)
            self.pQ.stateChanged.connect(self.handle_state)
            self.all_processes.append(self.pQ)
            print('script',script)
            self.pQ.start("python",[script])
        
        print(self.listScript)
        print (20*'#')
        self.refreshButton.setEnabled(True)
        self.tree.setEnabled(True)     
    
    def handle_stderr(self):
        process = self.sender() or self.pQ  # every test has its own process
        self.message(_decode(process.readAllStandardError()))
       
    def handle_stdout(self):
        process = self.sender() or self.pQ
        self.message(_decode(process.readAllStandardOutput()))

    def handle_state(self, state):
        states = {
            QProcess.ProcessState.NotRunning: 'Finish',
            QProcess.ProcessState.Starting: 'Starting',
            QProcess.ProcessState.Running: 'Running',
        }
        state_name = states.get(state, str(state))
        self.message(f"State changed: {state_name}")

    def message(self, s):
        self.text.appendPlainText(s)

class AutoRunScript(QMainWindow):
    def __init__(self):
        super().__init__()
        ########################## SCREEN PATH CONVERT #############################
        DacScreen = QT_DESIGNER / 'AutoTest.ui'
        loadUi(str(DacScreen),self)
        self.Dict = {}
        self.DictRunTest ={}
        # to store files in a list
        self.listDirectory = []
        self.dir_list = _list_test_dirs()
        self.dir_list.insert(0,'')
        print('dirList',self.dir_list)
        self.fileType = ".py"
        self.index = 0
        self.pQ = None
        self.all_processes = []
        self.setWindowTitle('AUTOMATION TEST')
        make_scalable(self, 500, 725)
        self.setStyleSheet(MainScreenStyle)
        self.tree.setStyleSheet(MainScreenStyle)
        self.tree.setHidden(False)
        self.tree.setHeaderLabels(["automation test"])
        self.tree.setHeaderLabels(['click refresh to expand test'])
        #######################################################################
    
        self.refreshButton.setStyleSheet(ButtonStyleOff2)
           # connect button to function on_click
        self.refreshButton.clicked.connect(self.test_refresh)
        
        self.runButton.setStyleSheet(ButtonStyleOff2)
           # connect button to function on_click
        self.runButton.clicked.connect(self.runTest)
        
        self.Button.setStyleSheet(ButtonStyleOff2)
           # connect button to function on_click
        self.Button.clicked.connect(self.testButton)
        
        #self.text.setReadOnly(True)
        
        self.thread_run_test = QThreadPool()
     
        #self.progress = QProgressBar(self)
        #self.progress.move(10,450)
        #self.progress.setRange(0, 100)
    def closeEvent(self, event):
        """
        - close dac table
        """
        state.mainWindow.closeRunAutoTest()    
    def testButton(self):
        # Kill all child processes
        for child in self.all_processes:
            child.kill()
            #self.pQ.kill()
        print('end proccess')
    
    def test_refresh(self):
        self.Dict.clear()
        self.DictRunTest.clear()
        self.listDirectory.clear()
        #self.testButton()
        self.tree.clear()
        self.tree.setHidden(False)
        self.tree.setHeaderLabels(["automation test"])
        for index,(root, dirs, file) in enumerate(os.walk(AUTO_TEST_PATH)):
            testFile= file.copy()
            testFile.sort(reverse=True)
            for f in file:
                if self.fileType in f:
                    if index == 0:
                        continue
                    if (self.dir_list[index].find(".") == -1):
                        self.Dict[self.dir_list[index]] = file
                        self.DictRunTest[self.dir_list[index]] = testFile
                    
        for department in self.dir_list[1:]:
            self.parent = QTreeWidgetItem(self.tree)
            if (department.find(".") == -1):
                self.parent.setExpanded(False)
                self.parent.setText(0,department)
                self.parent.setFlags(self.parent.flags() | Qt.ItemFlag.ItemIsAutoTristate | Qt.ItemFlag.ItemIsUserCheckable)
                self.listDirectory.append(department)
                self.listDirectory.sort()
                try:
                    for self.index_child ,employee in enumerate(self.Dict[department]):
                        self.child = QTreeWidgetItem(self.parent)
                        self.child.setFlags(self.child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        self.child.setText(0, employee)
                        self.child.setCheckState(0, Qt.CheckState.Unchecked)
                except KeyError:
                    continue
        # place the tree on the main window
        #self.setCentralWidget(self.tree)
      
        self.show()
    
    def runTest(self):
        self.text.clear()
        self.tree.setEnabled(False)
        self.refreshButton.setEnabled(False)
        print('go')
        self.runAllTest()
        #self.thread_run_test.start(self.runAllTest)
        print('ok')

    def runAllTest(self):
        self.listScript =[]
        self.all_processes = []
        for index in range(len(self.listDirectory)):
            iterator = QTreeWidgetItemIterator(self.tree,QTreeWidgetItemIterator.IteratorFlag.Checked)
            while iterator.value():
                print('ok123')
                self.item = iterator.value()
                res = any(self.item.text(0) in ele for ele in self.DictRunTest.get(self.listDirectory[index], []))
                if self.fileType in self.item.text(0): 
                    if res is True:
                        #self.pQ = QProcess(self)
                        #self.pQ.readyReadStandardOutput.connect(self.handle_stdout)
                        #self.pQ.readyReadStandardError.connect(self.handle_stderr)
                        #self.pQ.stateChanged.connect(self.handle_state)
                        #self.pQ.start("python",[f'allTest/{listDirectory[index]}/{self.item.text(0)}'])
                        #self.pQ.waitForFinished()
                        pathTest = f'{os.path.dirname(AUTO_TEST_PATH)}/{os.path.basename(AUTO_TEST_PATH)}/{self.listDirectory[index]}/{self.item.text(0)}'
                        self.listScript.append(pathTest)
                        #self.all_processes.append(self.pQ)
                        #self.all_processes.sort(reverse=True)
                iterator += 1
        for script in self.listScript:
            self.pQ = QProcess(self)
            self.pQ.readyReadStandardOutput.connect(self.handle_stdout)
            self.pQ.readyReadStandardError.connect(self.handle_stderr)
            self.pQ.stateChanged.connect(self.handle_state)
            self.all_processes.append(self.pQ)
            print('script',script)
            self.pQ.start("python",[script])
        
        print(self.listScript)
        print (20*'#')
        self.refreshButton.setEnabled(True)
        self.tree.setEnabled(True)     
    
    def handle_stderr(self):
        process = self.sender() or self.pQ  # every test has its own process
        self.message(_decode(process.readAllStandardError()))
       
    def handle_stdout(self):
        process = self.sender() or self.pQ
        self.message(_decode(process.readAllStandardOutput()))

    def handle_state(self, state):
        states = {
            QProcess.ProcessState.NotRunning: 'Finish',
            QProcess.ProcessState.Starting: 'Starting',
            QProcess.ProcessState.Running: 'Running',
        }
        state_name = states.get(state, str(state))
        self.message(f"State changed: {state_name}")

    def message(self, s):
        self.text.appendPlainText(s)

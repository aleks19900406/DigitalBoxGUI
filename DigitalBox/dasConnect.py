################################## IMPORTS #######################################
from time import sleep, time
import serial
import traceback
import socket
import datetime
import threading
import re
from contextlib import contextmanager
SEND_TIME = 0.1
ACK_MIN_VERSION = 3.20  # boxes with a higher version answer commands with "OK"
PORT = 9001             #ESP32 Server Port   
VERSION_RETRIES = 5     # the ESP32 reboots when the port is opened and may answer late
VERSION_WAIT = 2.0      # seconds to wait for the answer of one version request
VERSION_LINE = re.compile(r'(?<![\d.])(\d+\.\d+)(?![\d.])')  # number like 3.40 (not an IP address)
SERIAL_VERSION_WAIT = 0.5   # seconds to wait for the answer of one request on the serial port
SERIAL_QUICK_ATTEMPTS = 4   # requests before the box is reset
SERIAL_RESET_ATTEMPTS = 8   # requests after the reset
RESET_BOOT_TIME = 2         # seconds for the ESP32 to boot after the reset
SERIAL_WRITE_TIMEOUT = 1.0  # a write which does not finish means a stuck port
LOCK_TIMEOUT = 5.0          # seconds to wait until another thread finishes its serial exchange
WIFI_CONNECT_TIMEOUT = 5.0  # seconds for the TCP connection to the ESP32
WIFI_TIMEOUT = 3.0          # seconds to wait for an answer of the ESP32
MAX_COMMAND_FAILURES = 2    # commands in a row without "OK" (after all resends) -> box is lost
MAX_READ_FAILURES = 3       # digital input readings in a row without a valid answer -> box is lost
########################## COMMAND FOR BOX WITH ESP 32 ###########################
MAIN = "SET_MAIN"
DIGITAL_IN = "READ_IN_DATA"
DIGITAL_OUT = "SET_RELAY"
SET_DIGITAL_POT = 'SET_POT'
SET_PWM_1 = "SET_PWM1"
SET_PWM_2 ="SET_PWM2"
READ_PWM = "READ_PWM"
SET_VOLTAGE = "SET_VOLT"
READ_ADC = "READ_ADC"
READ_ADC_WIFI = "WiFi_ADC"
READ_PWM_WIFI = "WiFi_PWM"
################## COMMAND FOR BOX WITH ARDUINO MEGA #############################
SET_DAC = "SET_TEMP"
SET_DUTY = "SET_DC_PWM2kHz"
SET_FREQUENCY = "SET_SIG_f"
##################################################################################
CHECK_VERSION = 'VERZIJa'
errorNumber ='#'*50
analogOutDict = {
        0: "13,A",
        1: "12,D",
        2: "13,B",
        3: "12,C",
        4: "13,C",
        5: "12,B",
        6: "13,D",
        7: "12,A",
    }

def find_version(text):
    """Version number from the box answer ("3.40"), None when the text has no version line."""
    for line in text.splitlines():
        match = VERSION_LINE.search(line)
        if match:
            return match.group(1)
    return None

def Convert(string):
    list1=[]
    list1[:0]=string
    return list1

def convert_digital_in(read_digital_in):
    all_digital_in =[]
    if read_digital_in.split(' ')[3] == "":
        read_digital_in=read_digital_in + '0'
        #print('ok')
    for index in range(4):
        value = int(read_digital_in.split(' ', 4)[index])
        decimal = bin(value).replace('0b','')
        reverse = decimal[::-1]
        while len(reverse) < 8:
            reverse += '0'
        all_digital_in.extend([bool(int(item)) for item in Convert(reverse[::-1])])
    #print(all_digital_in)
    return all_digital_in


class ConnectionGuard:
    """
    Detects a lost box (unplugged cable, WiFi gone, box does not answer):
    - the port is closed and on_connection_lost() is called once
    - every later call fails at once with ConnectionError instead of waiting for timeouts again
    """
    lost = False
    command_failures = 0
    read_failures = 0
    on_connection_lost = None
    aborted = False

    def abort(self):
        """Thread-safe: a connect() in progress stops at its next check (the user cancelled the connecting)."""
        self.aborted = True

    def _check_aborted(self):
        if self.aborted:
            raise ConnectionError("connecting cancelled")

    def _reset_guard(self):
        self.lost = False
        self.command_failures = 0
        self.read_failures = 0

    def _check_alive(self):
        if self.lost:
            raise ConnectionError(f"Connection to {self.comport} is lost")

    def _command_failed(self, command):
        self.command_failures += 1
        if self.command_failures >= MAX_COMMAND_FAILURES:
            self._report_lost(f"no answer to {command}")

    def _read_failed(self, what):
        self.read_failures += 1
        if self.read_failures >= MAX_READ_FAILURES:
            self._report_lost(f"no valid answer to {what}")

    def _report_lost(self, reason):
        if self.lost:
            return
        self.lost = True
        print(f"Connection to {self.comport} lost: {reason}")
        try:
            self.ser.close()
        except Exception:
            pass
        callback = self.on_connection_lost
        if callback is not None:
            try:
                callback()
            except Exception:
                traceback.print_exc()


class GuardedPort:
    """
    Wraps a serial port / socket: an I/O error loses the box at once,
    a lost box fails at once (without waiting for a timeout again).
    A timeout is not an error of the port, the caller decides what it means.
    """
    def __init__(self, port, owner):
        self._port = port
        self._owner = owner

    def __getattr__(self, name):
        attribute = getattr(self._port, name)
        if not callable(attribute):
            return attribute

        def guarded(*args, **kwargs):
            if name != "close":
                self._owner._check_alive()
            try:
                result = attribute(*args, **kwargs)
            except TimeoutError:
                raise
            except OSError as error:  # includes serial.SerialException
                if name == "close":
                    raise
                self._owner._report_lost(f"{name}: {error}")
                raise ConnectionError(f"{name}: {error}") from error
            if name == "recv" and not result:  # the box closed the connection
                self._owner._report_lost("connection closed by the box")
                raise ConnectionError("connection closed by the box")
            return result
        return guarded


class SerialConnect(ConnectionGuard):
    """
    Connect to digital box:
    example:
    box = SERIALCONNECT('COM19')
    box.connect()
    box.main = 1
    box.disconnect()
    """
    def __init__(self,comport):
        ############################# BEGIN PARAMETERS ##################################
        self.comport = comport
        self._main = 0
        self._digital_in = []
        self._digital_out = [0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]
        self.digital_out_value = [0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]
        self.LIST_POT_VALUE =[0,0,0,0,0,0]
        self.LIST_DAC_VALUE =[32768,32768,32768,32768,32768,32768,32768,32768]
        self._set_pwm1 = 0
        self._set_pwm2 = 0
        self._digital_pot = []
        self._analog_out = []
        self._read_pwm = [0,0]
        self._set_dac = 0
        self._set_duty_cycle_out = 0
        self._frequency_out = 0
        self._set_voltage = 0
        self._read_adc = [0,0,0,0]
        # serial port is used from the GUI thread and from the worker thread
        self.lock = threading.RLock()
        # None = unknown, True = box answers "OK", False = box does not answer
        self.ack = None
    @contextmanager
    def _exclusive(self):
        """Only one thread talks to the box at a time (but never wait for it forever)."""
        if not self.lock.acquire(timeout=LOCK_TIMEOUT):
            raise TimeoutError("serial port is busy")
        try:
            yield
        finally:
            self.lock.release()

    def _send_command(self, command, retries=3, read_attempts=5):
        """
        Send command and wait for OK response.

        Returns:
            bool
        raises ConnectionError when the box is lost
        """
        with self._exclusive():
            self._check_alive()
            result = self._send_command_locked(command, retries, read_attempts)
        if not result:
            self._check_alive()  # the failed command may have lost the box
        return result

    def _send_command_locked(self, command, retries, read_attempts):
        # box firmware without acknowledgment: send only (as before)
        if self.ack is False:
            self.ser.write(command.encode())
            sleep(SEND_TIME)
            return True

        for retry in range(retries):

            self.ser.reset_input_buffer()

            t0 = time()
            self.ser.write(command.encode())

            for read_attempt in range(read_attempts):

                response = self.ser.readline().decode(errors="ignore").strip()

                if not response and self.ack is None:
                    print("Box does not answer with OK -> commands are sent without acknowledgment")
                    self.ack = False
                    return True

                if response:
                    print(
                        f"CMD='{command}' "
                        f"Retry={retry + 1}/{retries} "
                        f"Read={read_attempt + 1}/{read_attempts} "
                        f"Response='{response}'"
                    )

                if response.startswith("OK"):
                    self.ack = True
                    self.command_failures = 0
                    print(
                        f"Command OK in {time() - t0:.3f}s"
                    )
                    return True

            print(f"No response -> resend command: {command}")

        print(f"Command failed: {command}")
        self._command_failed(command)
        return False
    
    def connect(self):
        """
        - set baudrate serial communication
        - when serial is connected check box version
        
        self.ser = socket.socket()
        port = 9001             #ESP32 Server Port   
        self.ser.connect((self.comport, port))
          
        """
        self._reset_guard()
        try:
            self.ser = serial.Serial()
            self.ser.baudrate = 115200
            self.ser.port = self.comport
            self.ser.timeout= 0.2
            self.ser.write_timeout = SERIAL_WRITE_TIMEOUT
            self.ser.setDTR(False)
            self.ser.setRTS(False)
            self.ser.open()
            self.ser.reset_input_buffer()
            self.ser.reset_output_buffer()
            ##################check version #############
            VERSION = self.read_version(SERIAL_QUICK_ATTEMPTS)
            if not VERSION:
                print('Version not received -> reset box')
                self._check_aborted()
                self.reset_box()
                VERSION = self.read_version(SERIAL_RESET_ATTEMPTS)
            print('VERZIJA:',VERSION)
            # box versions <= 3.20 do not answer commands with "OK"
            if find_version(VERSION):
                self.ack = float(VERSION) > ACK_MIN_VERSION
                print('Command feedback:', self.ack)
        except:
            print('Device disconnected')
            x = datetime.datetime.now()
            dateAndTime = x.strftime("%c")
            with open('check_error.txt', 'a') as f:
                f.write(f'{errorNumber}{dateAndTime}{errorNumber}\n')
                f.write(traceback.format_exc())
                f.write(f'{errorNumber*2}\n')
            f.close()
            self.ser.close()
            raise
        self.ser = GuardedPort(self.ser, self)  # from now on a lost box is detected
        return VERSION

    def read_version(self, attempts):
        """
        Ask for the version until the box answers with a version number.
        Returns "3.40" or "" when the box did not send any version.
        """
        self.ser.reset_input_buffer()
        for attempt in range(attempts):
            self._check_aborted()
            self.ser.write(f'{CHECK_VERSION}'.encode())
            deadline = time() + SERIAL_VERSION_WAIT
            while time() < deadline:
                version = find_version(self.ser.readline().decode(errors="ignore"))
                if version:
                    return version
            print(f'Version not received ({attempt + 1}/{attempts})')
        return ""

    def reset_box(self):
        """Pulse EN of the ESP32 (RTS) and wait until it has booted."""
        self.ser.setDTR(False)
        self.ser.setRTS(True)
        sleep(0.1)
        self.ser.setRTS(False)
        sleep(RESET_BOOT_TIME)
        
    def disconnect(self):
        """
        close serial connection
        """
        try:
            self.ser.close()
        except OSError:
            pass
    ######################### main on/off #########################
    @property
    def main(self):
        return self._main
    @main.setter
    def main(self, value):

        if self._send_command(f"{MAIN},{value}"):
            self._main = value
        else:
            raise TimeoutError(f"{MAIN},{value}")
    @main.getter
    def main(self):
        """
        - get main value 
        - self.box.main
        """
        return self._main
    ########################## digital_in #########################
    @property
    def digital_in(self):
        return self._digital_in
    
    @digital_in.getter
    def digital_in(self):
        """
        -get digital in
        - self.box.digital_in[:] # get all digital in 
        - self.box.digital[0,1,2] # get digital in (0,1,2)
        - return type bool
        """
        with self._exclusive():
            self._check_alive()
            self.ser.write(f'{DIGITAL_IN}'.encode())
            sleep(SEND_TIME)
            try:
                value = convert_digital_in(self.ser.readline().decode())
            except (IndexError, ValueError):  # no answer or garbage
                self._read_failed(DIGITAL_IN)
                raise
            self.read_failures = 0
            return value
    ########################## digital_out #########################
    @property

    def digital_out(self):
        return self._digital_out

    #@digital_out.setter
    def set_digital_out(self, *parameters):

        number, value = parameters

        if isinstance(number, tuple):
            for index in number:
                self.digital_out_value[index] = int(value)
        else:
            self.digital_out_value[number] = int(value)

        convertInt = ''.join(map(str, self.digital_out_value))
        digital_out_number = int(convertInt, 2)

        if self._send_command(f"{DIGITAL_OUT},{digital_out_number}"):
            self._digital_out = list(map(bool, self.digital_out_value))
        else:
            raise TimeoutError("DIGITAL_OUT")
        
    @digital_out.getter
    def digital_out(self):
        """
        get digital_out
        print(self.box.digital_out)
        return bool
        """
        return self._digital_out
       
    ######################### Digital potentiometer ########################
    @property
    def digital_pot(self):
        return self._digital_pot
    #@digital_pot.setter
    def set_digital_pot(self, chip_output_list, chip_value=10):

        self.LIST_POT_VALUE.insert(0, chip_output_list[0])

        for chip_output in chip_output_list[1:]:

            if not self._send_command(
                f"{SET_DIGITAL_POT},{chip_output_list[0]},{chip_output},{chip_value}"
            ):
                raise TimeoutError("SET_DIGITAL_POT")

            self.LIST_POT_VALUE[chip_output + 1] = chip_value

        self._digital_pot = self.LIST_POT_VALUE
    @digital_pot.getter
    def digital_pot(self):
        return self._digital_pot
    ############################### SET_PWM_1 #############################
    @property
    def set_pwm1(self):
        return self._set_pwm1
    @set_pwm1.setter
    def set_pwm1(self, parameters):

        frequency, duty = parameters

        if self._send_command(f"{SET_PWM_1},{frequency},{duty}"):
            self._set_pwm1 = [frequency, duty]
        else:
            raise TimeoutError("SET_PWM_1")
    @set_pwm1.getter
    def set_pwm1(self):
        """get pwm1
        
        print(self.box.set_pwm1)
        """
        return self._set_pwm1
    ############################### SET_PWM_2 #############################
    @property
    def set_pwm2(self):
        return self._set_pwm2
    @set_pwm2.setter
    def set_pwm2(self, parameters):

        frequency, duty = parameters

        if self._send_command(f"{SET_PWM_2},{frequency},{duty}"):
            self._set_pwm2 = [frequency, duty]
        else:
            raise TimeoutError("SET_PWM_2")
    @set_pwm2.getter
    def set_pwm2(self):
        """
        get pwm2
        print(self.box.set_pwm2)
        """
        return self._set_pwm2
     ############################### READ_PWM #############################
    @property
    def read_pwm(self):
        return self._read_pwm
    
    @read_pwm.getter
    def read_pwm(self):
        """
        read pwm
        - self.box.read_pwm  - read pwm1 and pwm2
        return
        type dict
        [{"d":d1,"f":f1,},{"d":d2,"f":f2}]
        example:
        read_pwm_all[0]['f'] get frequency form pmw 1
       
        read_pwm_all[1]['d'] get duty form pwm 2
        """
        with self._exclusive():
            self._check_alive()
            self.ser.write(f'{READ_PWM},1'.encode())
            sleep(SEND_TIME)
            f1 = self.ser.readline().decode().strip()
            d1 = self.ser.readline().decode().strip()
            print('read pwm1:',f1,d1)
            self.ser.write(f'{READ_PWM},2'.encode())
            sleep(SEND_TIME)
            f2 = self.ser.readline().decode().strip()
            d2 = self.ser.readline().decode().strip()
            print('read pwm2:',f2,d2)
        readPwm1 = {"d":d1,"f":f1,}
        readPwm2 = {"d":d2,"f":f2,}
        self._read_pwm = [readPwm1,readPwm2]
        return self._read_pwm
    ############################### SET_DAC #############################
    @property
    def analog_out(self):
        return self._analog_out
    #@analog_out.setter
    def set_analog_out(self, dac_number, chip_value=10):

        """
        dac_number = int number(0-7) or tuple (0,1,2)
        value  = int value (0-65535) 
        self.box.set_analog_out(dac_number,value)
        example:
        self.box.set_analog_out(0,40000) set first analog output to value 40000
        self.box.set_analog_out((0,2,3),1000) set analog output(0,2,3) to value 1000
        """
        tempList = []
        if type(dac_number) == int:
            setAnalog = analogOutDict[dac_number]
            self.ser.write(f'{SET_DAC},{setAnalog},{chip_value}'.encode())
            #print(f'{SET_DAC},{setAnalog},{chip_value}',t1-t0)
            self.LIST_DAC_VALUE[dac_number]= chip_value
        if type(dac_number) == tuple:
            for number in dac_number:
                tempList.append(analogOutDict[number])
                tempList.append(chip_value)
                self.LIST_DAC_VALUE[number]= chip_value
            listToStr = ','.join(map(str, tempList))
            self.ser.write(f'{SET_DAC},{listToStr}'.encode())
            self.LIST_DAC_VALUE[number]= chip_value
        sleep(2)
        self._analog_out = self.LIST_DAC_VALUE
    
    @analog_out.getter
    def analog_out(self):
        """
            get analog output
        print(self.box.analog_out)
        
        """
        return self._analog_out

    ######################### SET_DUTY ####################################
    @property
    def duty_cycle_out(self):
        return self._duty_cycle_out
    @duty_cycle_out.setter
    def duty_cycle_out(self, value):

        if self._send_command(f"{SET_DUTY},{value}"):
            self._duty_cycle_out = value
        else:
            raise TimeoutError("SET_DUTY")
    @duty_cycle_out.getter
    def duty_cycle_out(self):
        """
        get
        print(self.box.duty_cycle_out)
        """
        return self._duty_cycle_out
    
    
    ######################### SET_FREQUENCY ###############################
    @property
    def frequency_out(self):
        return self._frequency_out
    @frequency_out.setter
    def frequency_out(self, frequency):

        if self._send_command(f"{SET_FREQUENCY},{frequency}"):
            self._frequency_out = frequency
        else:
            raise TimeoutError("SET_FREQUENCY")
    @frequency_out.getter
    def frequency_out(self):
        """
        get
        print(self.box.frequency_out)
        
        """
        return self._frequency_out
    
    ############################## SET_VOLTAGE ##############################
    @property
    def set_voltage(self):
        return self._set_voltage
    @set_voltage.setter
    def set_voltage(self, parameters):

        output, value = parameters

        if self._send_command(
            f"{SET_VOLTAGE},{output},{value}"
        ):
            self._set_voltage = [output, value]
        else:
            raise TimeoutError("SET_VOLTAGE")
    @set_voltage.getter
    def set_voltage(self):
        """
        get
        print(self.set_voltage)
        return
        list [value0,value1,value2,value3]
        """
        return self._set_voltage
    ############################## READ_ADC #################################
    @property
    def read_adc(self):
        return self._read_adc
    @read_adc.getter
    def read_adc(self):
        """
        self.box.read_adc -read all ADC(0-3)
        return
        list [adc0,adc1,adc2,adc3]
        example:
        self.box.read_adc[0] get value for first adc input
        return
        list [adc0]
        """
        with self._exclusive():
            self._check_alive()
            self.ser.write(f'{READ_ADC}#'.encode())
            sleep(SEND_TIME*2)
            for index in range(4):
                self._read_adc[index] = float(self.ser.readline().decode().strip())
        return self._read_adc

class WifiEsp32Connect(ConnectionGuard):
    """
    Connect to digital box:
    example:
    box = WifiEsp32Connect('192.168.1.15')
    box.connect()
    box.main = 1
    box.disconnect()
    """
    def __init__(self,comport):
        ############################# BEGIN PARAMETERS ##################################
        self.comport = comport
        self._main = 0
        self._digital_in = []
        self._digital_out = [0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]
        self.digital_out_value = [0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]
        self.LIST_POT_VALUE =[0,0,0,0,0,0]
        self.LIST_DAC_VALUE =[32768,32768,32768,32768,32768,32768,32768,32768]
        self._set_pwm1 = 0
        self._set_pwm2 = 0
        self._digital_pot = []
        self._analog_out = []
        self._read_pwm = [0,0]
        self._set_dac = 0
        self._set_duty_cycle_out = 0
        self._frequency_out = 0
        self._set_voltage = 0
        self._read_adc = [0,0,0,0]
    
    def connect(self):
        self._reset_guard()
        try:
            self.ser = socket.socket() 
            self.ser.settimeout(WIFI_CONNECT_TIMEOUT)  # an unreachable box must not block for ~20 s
            self.ser.connect((self.comport, PORT))
            self._check_aborted()
            sleep(0.5)  # the version request is repeated, a longer pause is not needed
            VERSION = self.read_version()
            self.ser.settimeout(WIFI_TIMEOUT)  # timeout of the later readings
            print('VERZIJA:',VERSION)
        except:
            print('Device disconnected')
            x = datetime.datetime.now()
            dateAndTime = x.strftime("%c")
            with open('check_error.txt', 'a') as f:
                f.write(f'{errorNumber}{dateAndTime}{errorNumber}\n')
                f.write(traceback.format_exc())
                f.write(f'{errorNumber*2}\n')
            f.close()
            self.ser.close()
            raise
        self.ser = GuardedPort(self.ser, self)  # from now on a lost box is detected
        return VERSION

    def read_version(self):
        """
        Ask for the version until the box answers with a version number.
        Returns "3.40" or "" when the box did not send any version.
        """
        self.ser.settimeout(VERSION_WAIT)
        for attempt in range(VERSION_RETRIES):
            self._check_aborted()
            self.ser.send(f'{CHECK_VERSION}#'.encode())
            try:
                version = find_version(self.ser.recv(1024).decode(errors="ignore"))
            except socket.timeout:
                version = None
            if version:
                return version
            print(f'Version not received ({attempt + 1}/{VERSION_RETRIES})')
            sleep(SEND_TIME*10)
        return ""
    
    def disconnect(self):
        try:
            self.ser.send(f'STOP#'.encode())
            sleep(SEND_TIME)
        except OSError:  # the box is already gone
            pass
        try:
            self.ser.close()
        except OSError:
            pass
    
    ######################### main on/off #########################
    @property
    def main(self):
        return self._main
    @main.setter
    def main(self,value):
        """
        - set main value
        - self.box.main = 0 / 1
        """
        self.ser.send(f'{MAIN},{value}#'.encode())
        self._main = value
        sleep(SEND_TIME)
    @main.getter
    def main(self):
        """
        - get main value 
        - self.box.main
        """
        return self._main
    ########################## digital_in #########################
    @property
    def digital_in(self):
        return self._digital_in
    
    @digital_in.getter
    def digital_in(self):
        """
        -get digital in
        - self.box.digital_in[:] # get all digital in 
        - self.box.digital[0,1,2] # get digital in (0,1,2)
        - return type bool
        """
        self.ser.send(f'{DIGITAL_IN}#'.encode())
        sleep(SEND_TIME*4)
        try:
            value = convert_digital_in(self.ser.recv(1024).decode())
        except (TimeoutError, IndexError, ValueError):  # no answer or garbage
            self._read_failed(DIGITAL_IN)
            raise
        self.read_failures = 0
        return value
    ########################## digital_out #########################
    @property

    def digital_out(self):
        return self._digital_out

    #@digital_out.setter
    def set_digital_out(self,*parameters):
        """
        - number type int or tuple
        - value type int
        - self.box.set_digital_out(number,value)
        - self.box.set_digital_out(0,1) set first output to True
        - self.box.set_digital_out([0,1,2],0) set output(0,1,2) to False
        """
        number,value = parameters
        if isinstance(number,tuple):
            for index in number:
                self.digital_out_value[index] = int(value)
        else:
            self.digital_out_value[number] = int(value)
        convertInt = ''.join(map(str, self.digital_out_value))
        digital_out_number = int(convertInt,2)
        self.ser.send(f'{DIGITAL_OUT},{digital_out_number}#'.encode())
        self._digital_out = list(map(bool,self.digital_out_value))
        sleep(SEND_TIME*2)
        
    @digital_out.getter
    def digital_out(self):
        """
        get digital_out
        print(self.box.digital_out)
        return bool
        """
        return self._digital_out
       
    ######################### Digital potentiometer ########################
    @property
    def digital_pot(self):
        return self._digital_pot
    #@digital_pot.setter
    def set_digital_pot(self,chip_output_list,chip_value = 10):
        """_summary_

        Args:
            chip_output_list (_type_): _description_
            chip_value (int, optional): _description_. Defaults to 10.
         
        - self.box.set_digital_pot([chip_select,chip_output],value)
        fist list number is chip select = 1
        other list is chip output
        - self.box.set_digital_pot([1,0,1],45) on first chip in chip number 0 and 1 set value 45
        """
        self.LIST_POT_VALUE.insert(0,chip_output_list[0])
        for chip_output in chip_output_list[1:]:
            self.ser.send(f'{SET_DIGITAL_POT},{chip_output_list[0]},{chip_output},{chip_value}#'.encode())
            sleep(SEND_TIME*2)
            self.LIST_POT_VALUE[chip_output+1]= chip_value
        self._digital_pot = self.LIST_POT_VALUE
    @digital_pot.getter
    def digital_pot(self):
        return self._digital_pot
    ############################### SET_PWM_1 #############################
    @property
    def set_pwm1(self):
        return self._set_pwm1
    @set_pwm1.setter
    def set_pwm1(self,parameters):
        """
        - self.box.set_pwm1 = (1000,20) set freq(1000) and duty(20)
        first argument is frequency
        second argument is duty
        """
        frequency,duty = parameters
        self.ser.send(f'{SET_PWM_1},{frequency},{duty}#'.encode())
        #print(f'{SET_PWM_1},{frequency},{duty}#')
        self._set_pwm1 = [frequency,duty]
        sleep(SEND_TIME)
    @set_pwm1.getter
    def set_pwm1(self):
        """get pwm1
        
        print(self.box.set_pwm1)
        """
        return self._set_pwm1
    ############################### SET_PWM_2 #############################
    @property
    def set_pwm2(self):
        return self._set_pwm2
    @set_pwm2.setter
    def set_pwm2(self,parameters):
        """
        - self.box.set_pwm2 = (1000,20) set freq(1000) and duty(20)
        first argument is frequency
        second argument is duty
        """
        frequency,duty = parameters
        self.ser.send(f'{SET_PWM_2},{frequency},{duty}#'.encode())
        self._set_pwm2 = [frequency,duty]
        #print(f'{SET_PWM_2},{frequency},{duty}#')
        sleep(SEND_TIME)
    @set_pwm2.getter
    def set_pwm2(self):
        """
        get pwm2
        print(self.box.set_pwm2)
        """
        return self._set_pwm2
     ############################### READ_PWM #############################
    @property
    def read_pwm(self):
        return self._read_pwm
    
    @read_pwm.getter
    def read_pwm(self):
        """
        read pwm
        - self.box.read_pwm  - read pwm1 and pwm2
        return
        type dict
        [{"d":d1,"f":f1,},{"d":d2,"f":f2}]
        example:
        read_pwm[0]['f'] get frequency form pmw 1
       
        read_pwm[1]['d'] get duty form pwm 2
        """
        self.ser.send(f'{READ_PWM_WIFI},1#'.encode())
        sleep(SEND_TIME*4)
        read_pwm_duty1 = self.ser.recv(1024).decode().replace("\r","").split(' ')
        self.ser.send(f'{READ_PWM_WIFI},2#'.encode())
        sleep(SEND_TIME*4)
        read_pwm_duty2 = self.ser.recv(1024).decode().replace("\r","").split(' ')
        readPwm1 = {"d":read_pwm_duty1[1],"f":read_pwm_duty1[0],}
        readPwm2 = {"d":read_pwm_duty2[1],"f":read_pwm_duty2[0],}
        self._read_pwm = [readPwm1,readPwm2]
        return self._read_pwm
    ############################### SET_DAC #############################
    @property
    def analog_out(self):
        return self._analog_out
    #@analog_out.setter
    def set_analog_out(self,dac_number,chip_value = 10):
        """
        dac_number = int number(0-7) or tuple (0,1,2)
        value  = int value (0-65535) 
        self.box.set_analog_out(dac_number,value)
        example:
        self.box.set_analog_out(0,40000) set first analog output to value 40000
        self.box.set_analog_out((0,2,3),1000) set analog output(0,2,3) to value 1000
        """
        tempList = []
        if type(dac_number) == int:
            setAnalog = analogOutDict[dac_number]
            self.ser.send(f'{SET_DAC},{setAnalog},{chip_value}#'.encode())
            self.LIST_DAC_VALUE[dac_number]= chip_value
        if type(dac_number) == tuple:
            for number in dac_number:
                tempList.append(analogOutDict[number])
                tempList.append(chip_value)
                self.LIST_DAC_VALUE[number]= chip_value
            listToStr = ','.join(map(str, tempList))
            self.ser.send(f'{SET_DAC},{listToStr}#'.encode())
            self.LIST_DAC_VALUE[number]= chip_value
        sleep(2)
        self._analog_out = self.LIST_DAC_VALUE
    
    @analog_out.getter
    def analog_out(self):
        """
            get analog output
        print(self.box.analog_out)
        
        """
        return self._analog_out

    ######################### SET_DUTY ####################################
    @property
    def duty_cycle_out(self):
        return self._duty_cycle_out
    @duty_cycle_out.setter
    def duty_cycle_out(self,value):
        """
        self.box.duty_cycle_out = 20 - set duty to 20%
        """
        self.ser.send(f'{SET_DUTY},{value}#'.encode())
        self._duty_cycle_out = value
        sleep(SEND_TIME)
    @duty_cycle_out.getter
    def duty_cycle_out(self):
        """
        get
        print(self.box.duty_cycle_out)
        """
        return self._duty_cycle_out
    
    
    ######################### SET_FREQUENCY ###############################
    @property
    def frequency_out(self):
        return self._frequency_out
    @frequency_out.setter
    def frequency_out(self,frequency):
        """
        self.box.frequency_out = 1500 - set frequency to 1500 Hz
        """
        self.ser.send(f'{SET_FREQUENCY},{frequency}#'.encode())
        self._frequency_out = frequency
        sleep(SEND_TIME)
    @frequency_out.getter
    def frequency_out(self):
        """
        get
        print(self.box.frequency_out)
        
        """
        return self._frequency_out
    
    ############################## SET_VOLTAGE ##############################
    @property
    def set_voltage(self):
        return self._set_voltage
    @set_voltage.setter
    def set_voltage(self,parameters):
        """ 
        output type int(0-3)
        value type float(0,5.0)
        
        self.box.set_voltage = (output,value)
        example:
        self.box.set_voltage = (0,4.3) set first voltage out to 4.3 V
        
        """
        output,value = parameters
        self.ser.send(f'{SET_VOLTAGE},{output},{value}#'.encode())
        self._set_voltage = [output,value]
        sleep(SEND_TIME*2)
    @set_voltage.getter
    def set_voltage(self):
        """
        get
        print(self.set_voltage)
        return
        list [value0,value1,value2,value3]
        """
        return self._set_voltage
    ############################## READ_ADC #################################
    @property
    def read_adc(self):
        return self._read_adc
    @read_adc.getter
    def read_adc(self):
        """
        self.box.read_adc -read all ADC(0-3)
        return
        list [adc0,adc1,adc2,adc3]
        example:
        self.box.read_adc[0] get value for first adc input
        return
        list [adc0]
        """
        self.ser.send(f'{READ_ADC_WIFI}#'.encode())
        sleep(SEND_TIME*2)
        self._read_adc= self.ser.recv(1024).decode().split(' ')
        return self._read_adc

"""box = WifiEsp32Connect("192.168.1.35")

box = SerialConnect("COM24")
box.connect()
sleep(3)
for index in range(10):
    print('index:',index)
    box.main = 1
    sleep(0.01)
    box.main = 0
    sleep(0.01)
box.disconnect()

box = SerialConnect("COM24")
box.connect()
sleep(3)
for index in range(20):
    print('read pwm:',box.read_pwm)
    sleep(0.3)
box.disconnect()"""

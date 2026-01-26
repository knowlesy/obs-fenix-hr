# OBS Fenix HR

A cross-platform app to display your Garmin Fenix 6 (or compatible) heart rate live in OBS, using Bluetooth (BLE) or ANT+.

## Features
- Live heart rate display from your Garmin Fenix 6
- Works with BLE (no dongle needed) or ANT+ (USB stick required)
- Beautiful, modern overlay for OBS (browser source)
- Animated heart and color-coded HR zones
- Live line chart of the last 60 seconds
- Simple text file output for use as a text source
- Auto-reconnects if the watch disconnects
- Demo mode for testing without a device

## Requirements
- Python 3.8+
- macOS, Windows, or Linux
- For BLE: Built-in Bluetooth (most laptops)
- For ANT+: ANT+ USB stick (Garmin, Dynastream, etc)
- Garmin Fenix 6 (or any device that broadcasts standard BLE Heart Rate)
- OBS Studio

## Setup

### 1. Clone the repo
```bash
git clone https://github.com/knowlesy/obs-fenix-hr.git
cd obs-fenix-hr
```

### 2. Create a virtual environment and install dependencies
```bash
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 3. (macOS only) Install libusb for ANT+ support
```bash
brew install libusb
```

### 4. Set your Garmin to broadcast HR
- On your watch: **Settings → Sensors & Accessories → Wrist Heart Rate → Broadcast Heart Rate**
- Or start an activity with HR broadcasting enabled

## Usage

### BLE (Bluetooth) mode (default, recommended)
```bash
python hr_monitor_ble.py
```

### ANT+ mode (if you have a USB stick)
```bash
python hr_monitor.py
```

- The app will start a web server at `http://localhost:8765`
- Output files are in the `output/` folder

## OBS Integration

### Browser Source (recommended)
- Add a **Browser Source** in OBS
- URL: `http://localhost:8765/overlay`
- Width: `550`, Height: `120`
- Check "Refresh browser when scene becomes active"

### Text Source (simple)
- Add a **Text** source
- Enable "Read from file"
- Select: `output/heart_rate.txt`

## Customization
- Edit `hr_monitor_ble.py` or `hr_monitor.py` to change overlay style, chart, or HR zones

## Troubleshooting
- If you see "Could not find ANT+ USB stick", check your USB and try `brew install libusb` (macOS)
- If BLE doesn't work, check Bluetooth permissions in your OS
- If no HR is received, make sure your watch is broadcasting and not paired to another device
- Demo mode will run if no device is found (for testing)

## License
MIT


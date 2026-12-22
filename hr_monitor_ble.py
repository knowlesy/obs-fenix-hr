#!/usr/bin/env python3
"""
Garmin Fenix 6 Heart Rate Monitor for OBS (BLE Version)
Reads heart rate via Bluetooth Low Energy and serves it for OBS display.
"""

import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from threading import Thread

# BLE imports
try:
    from bleak import BleakScanner, BleakClient
    from bleak.backends.device import BLEDevice
except ImportError:
    print("Error: bleak library not found.")
    print("Install it with: pip install bleak")
    sys.exit(1)

# Web server imports
from http.server import HTTPServer, SimpleHTTPRequestHandler
import socketserver

# Bluetooth Heart Rate Service UUIDs
HR_SERVICE_UUID = "0000180d-0000-1000-8000-00805f9b34fb"
HR_MEASUREMENT_UUID = "00002a37-0000-1000-8000-00805f9b34fb"

# Configuration
OUTPUT_DIR = Path(__file__).parent / "output"
HR_TEXT_FILE = OUTPUT_DIR / "heart_rate.txt"
HR_JSON_FILE = OUTPUT_DIR / "heart_rate.json"
WEB_PORT = 8765
HR_HISTORY_SECONDS = 60  # Keep 60 seconds of history
HR_STALE_SECONDS = 10  # Blank the reading after this long without a new one

# Global state
current_hr = 0
last_update = None
connected_device = None
hr_history = []  # List of (timestamp, hr) tuples


def parse_heart_rate(data: bytearray) -> int:
    """Parse heart rate from BLE heart rate measurement characteristic."""
    # First byte contains flags
    flags = data[0]
    
    # Bit 0: Heart Rate Value Format
    # 0 = UINT8, 1 = UINT16
    hr_format = flags & 0x01
    
    if hr_format == 0:
        # Heart rate is in the second byte as UINT8
        return data[1]
    else:
        # Heart rate is in bytes 2-3 as UINT16 (little endian)
        return int.from_bytes(data[1:3], byteorder='little')


def update_output_files():
    """Update text and JSON files with current HR."""
    OUTPUT_DIR.mkdir(exist_ok=True)
    
    # Write plain text file (for OBS Text source)
    HR_TEXT_FILE.write_text(f"{current_hr}" if current_hr else "--")
    
    # Write JSON file (for advanced usage)
    data = {
        "heart_rate": current_hr,
        "timestamp": last_update.isoformat() if last_update else None,
        "unit": "BPM",
        "device": connected_device
    }
    HR_JSON_FILE.write_text(json.dumps(data, indent=2))


def clear_heart_rate():
    """Blank the reading so an old number is never shown as live."""
    global current_hr
    if current_hr:
        current_hr = 0
        update_output_files()


def hr_notification_handler(sender, data: bytearray):
    """Handle incoming heart rate notifications."""
    global current_hr, last_update, hr_history
    
    hr = parse_heart_rate(data)
    if hr > 0:
        current_hr = hr
        last_update = datetime.now()
        
        # Add to history
        hr_history.append((last_update.timestamp(), hr))
        
        # Trim history to last 60 seconds
        cutoff = last_update.timestamp() - HR_HISTORY_SECONDS
        hr_history = [(t, h) for t, h in hr_history if t >= cutoff]
        
        print(f"❤️  Heart Rate: {current_hr} BPM")
        update_output_files()


async def scan_for_hr_devices(timeout: float = 10.0) -> list:
    """Scan for BLE devices with Heart Rate service."""
    print(f"🔍 Scanning for BLE heart rate devices ({timeout}s)...")
    print("   Make sure your Garmin Fenix 6 is broadcasting HR")
    print()
    
    hr_devices = []
    
    def detection_callback(device: BLEDevice, advertisement_data):
        # Check if device advertises Heart Rate service
        if HR_SERVICE_UUID in advertisement_data.service_uuids:
            if device not in hr_devices:
                hr_devices.append(device)
                print(f"   Found: {device.name or 'Unknown'} ({device.address})")
    
    scanner = BleakScanner(detection_callback=detection_callback)
    await scanner.start()
    await asyncio.sleep(timeout)
    await scanner.stop()
    
    return hr_devices


async def connect_and_monitor(device: BLEDevice):
    """Connect to a BLE device and start monitoring heart rate."""
    global connected_device
    
    print(f"\n🔗 Connecting to {device.name or device.address}...")
    
    async with BleakClient(device) as client:
        if not client.is_connected:
            print("❌ Failed to connect!")
            return
        
        connected_device = device.name or device.address
        print(f"✅ Connected to {connected_device}!")
        print("\n📊 Receiving heart rate data... (Press Ctrl+C to stop)\n")
        
        # Subscribe to heart rate notifications
        await client.start_notify(HR_MEASUREMENT_UUID, hr_notification_handler)
        
        # Keep connection alive
        try:
            while client.is_connected:
                await asyncio.sleep(1)
                if current_hr and (datetime.now() - last_update).total_seconds() > HR_STALE_SECONDS:
                    print("⚠️  No heart rate from the watch, blanking the display")
                    clear_heart_rate()
        except asyncio.CancelledError:
            pass
        finally:
            clear_heart_rate()
            try:
                await client.stop_notify(HR_MEASUREMENT_UUID)
            except:
                pass
    
    print("\n⚠️  Disconnected from device")


async def auto_reconnect_monitor():
    """Continuously scan and connect to HR devices."""
    while True:
        try:
            # Scan for devices
            devices = await scan_for_hr_devices(timeout=10.0)
            
            if not devices:
                print("\n⚠️  No heart rate devices found. Retrying in 5 seconds...")
                print("   Tips:")
                print("   - On Fenix 6: Settings → Sensors → Wrist Heart Rate → Broadcast")
                print("   - Or start an activity with HR broadcasting enabled")
                print()
                await asyncio.sleep(5)
                continue
            
            # If multiple devices, let user choose or pick first
            if len(devices) == 1:
                device = devices[0]
            else:
                print(f"\n📱 Found {len(devices)} devices:")
                for i, d in enumerate(devices):
                    print(f"   [{i+1}] {d.name or 'Unknown'} ({d.address})")
                
                # Auto-select first device (or could prompt user)
                device = devices[0]
                print(f"\n   Auto-selecting: {device.name or device.address}")
            
            # Connect and monitor
            await connect_and_monitor(device)
            
            # If we get here, we disconnected - try again
            print("🔄 Reconnecting in 3 seconds...")
            await asyncio.sleep(3)
            
        except Exception as e:
            print(f"❌ Error: {e}")
            print("🔄 Retrying in 5 seconds...")
            await asyncio.sleep(5)


class OBSWebHandler(SimpleHTTPRequestHandler):
    """HTTP handler for serving the OBS overlay."""
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(OUTPUT_DIR), **kwargs)
    
    def do_GET(self):
        if self.path == '/hr':
            # Return current heart rate as JSON
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            
            data = {
                "heart_rate": current_hr,
                "timestamp": last_update.isoformat() if last_update else None,
                "device": connected_device
            }
            self.wfile.write(json.dumps(data).encode())
        elif self.path == '/hr/history':
            # Return heart rate history for chart
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            
            now = time.time()
            data = {
                "history": [{"t": t - now, "hr": h} for t, h in hr_history if now - t <= HR_HISTORY_SECONDS],  # relative time (negative seconds ago)
                "current": current_hr,
                "timestamp": last_update.isoformat() if last_update else None
            }
            self.wfile.write(json.dumps(data).encode())
        elif self.path == '/' or self.path == '/overlay':
            # Serve the overlay HTML
            self.send_response(200)
            self.send_header('Content-type', 'text/html')
            self.end_headers()
            self.wfile.write(get_overlay_html().encode())
        else:
            super().do_GET()
    
    def log_message(self, format, *args):
        # Suppress access logs
        pass


def get_overlay_html():
    """Generate the HTML overlay for OBS Browser Source."""
    return '''<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        
        body {
            background: transparent;
            font-family: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif;
            overflow: hidden;
        }
        
        .hr-container {
            display: flex;
            align-items: center;
            gap: 20px;
            padding: 15px 20px;
            background: rgba(0, 0, 0, 0.7);
            border-radius: 15px;
            border: 2px solid rgba(255, 255, 255, 0.2);
        }
        
        .heart-icon {
            font-size: 40px;
            animation: pulse 1s ease-in-out infinite;
        }
        
        @keyframes pulse {
            0%, 100% { transform: scale(1); }
            50% { transform: scale(1.1); }
        }
        
        .hr-display {
            display: flex;
            flex-direction: column;
            min-width: 90px;
        }
        
        .hr-value {
            font-size: 52px;
            font-weight: bold;
            color: #ff4444;
            text-shadow: 2px 2px 4px rgba(0, 0, 0, 0.5);
            line-height: 1;
        }
        
        .hr-unit {
            font-size: 16px;
            color: #ffffff;
            opacity: 0.8;
            text-transform: uppercase;
            letter-spacing: 2px;
        }
        
        .no-signal {
            color: #888888;
        }
        
        /* Zone colors */
        .zone-rest { color: #888888; }
        .zone-warm { color: #4CAF50; }
        .zone-fat-burn { color: #8BC34A; }
        .zone-cardio { color: #FFC107; }
        .zone-hard { color: #FF9800; }
        .zone-max { color: #f44336; }
        
        /* Chart styles */
        .chart-wrapper {
            position: relative;
            width: 280px;
            height: 70px;
            border-left: 1px solid rgba(255, 255, 255, 0.2);
            padding-left: 15px;
        }
        
        #hrChart {
            width: 100%;
            height: 100%;
        }
        
        .chart-labels {
            position: absolute;
            top: 0;
            right: 0;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            height: 100%;
            font-size: 10px;
            color: rgba(255, 255, 255, 0.4);
            pointer-events: none;
        }
    </style>
</head>
<body>
    <div class="hr-container">
        <div class="heart-icon">❤️</div>
        <div class="hr-display">
            <div class="hr-value" id="hrValue">--</div>
            <div class="hr-unit">BPM</div>
        </div>
        <div class="chart-wrapper">
            <canvas id="hrChart"></canvas>
            <div class="chart-labels">
                <span id="maxLabel">--</span>
                <span id="minLabel">--</span>
            </div>
        </div>
    </div>
    
    <script>
        const canvas = document.getElementById('hrChart');
        const ctx = canvas.getContext('2d');
        let hrHistory = [];
        
        function getZoneClass(hr) {
            if (hr <= 0) return 'no-signal';
            if (hr < 100) return 'zone-rest';
            if (hr < 120) return 'zone-warm';
            if (hr < 140) return 'zone-fat-burn';
            if (hr < 160) return 'zone-cardio';
            if (hr < 180) return 'zone-hard';
            return 'zone-max';
        }
        
        function drawChart() {
            const rect = canvas.getBoundingClientRect();
            canvas.width = rect.width * 2;
            canvas.height = rect.height * 2;
            ctx.scale(2, 2);
            
            const width = rect.width;
            const height = rect.height;
            const padding = { top: 3, right: 25, bottom: 3, left: 0 };
            const chartWidth = width - padding.left - padding.right;
            const chartHeight = height - padding.top - padding.bottom;
            
            ctx.clearRect(0, 0, width, height);
            
            if (hrHistory.length < 2) {
                document.getElementById('maxLabel').textContent = '--';
                document.getElementById('minLabel').textContent = '--';
                ctx.fillStyle = 'rgba(255, 255, 255, 0.3)';
                ctx.font = '11px sans-serif';
                ctx.textAlign = 'center';
                ctx.fillText('Waiting...', width / 2, height / 2);
                return;
            }
            
            const hrs = hrHistory.map(p => p.hr);
            let minHR = Math.min(...hrs);
            let maxHR = Math.max(...hrs);
            
            const range = maxHR - minHR;
            if (range < 20) {
                const mid = (maxHR + minHR) / 2;
                minHR = mid - 12;
                maxHR = mid + 12;
            } else {
                minHR -= 3;
                maxHR += 3;
            }
            
            document.getElementById('maxLabel').textContent = Math.round(maxHR);
            document.getElementById('minLabel').textContent = Math.round(minHR);
            
            // Draw filled area
            ctx.beginPath();
            hrHistory.forEach((point, i) => {
                const x = padding.left + ((point.t + 60) / 60) * chartWidth;
                const y = padding.top + chartHeight - ((point.hr - minHR) / (maxHR - minHR)) * chartHeight;
                if (i === 0) ctx.moveTo(x, y);
                else ctx.lineTo(x, y);
            });
            
            const lastX = padding.left + ((hrHistory[hrHistory.length - 1].t + 60) / 60) * chartWidth;
            ctx.lineTo(lastX, padding.top + chartHeight);
            ctx.lineTo(padding.left + ((hrHistory[0].t + 60) / 60) * chartWidth, padding.top + chartHeight);
            ctx.closePath();
            
            const fillGradient = ctx.createLinearGradient(0, padding.top, 0, padding.top + chartHeight);
            fillGradient.addColorStop(0, 'rgba(255, 68, 68, 0.5)');
            fillGradient.addColorStop(1, 'rgba(255, 68, 68, 0.05)');
            ctx.fillStyle = fillGradient;
            ctx.fill();
            
            // Draw line
            ctx.beginPath();
            hrHistory.forEach((point, i) => {
                const x = padding.left + ((point.t + 60) / 60) * chartWidth;
                const y = padding.top + chartHeight - ((point.hr - minHR) / (maxHR - minHR)) * chartHeight;
                if (i === 0) ctx.moveTo(x, y);
                else ctx.lineTo(x, y);
            });
            
            ctx.strokeStyle = '#ff4444';
            ctx.lineWidth = 2;
            ctx.lineCap = 'round';
            ctx.lineJoin = 'round';
            ctx.stroke();
            
            // Current point
            if (hrHistory.length > 0) {
                const last = hrHistory[hrHistory.length - 1];
                const x = padding.left + ((last.t + 60) / 60) * chartWidth;
                const y = padding.top + chartHeight - ((last.hr - minHR) / (maxHR - minHR)) * chartHeight;
                
                ctx.beginPath();
                ctx.arc(x, y, 4, 0, Math.PI * 2);
                ctx.fillStyle = '#ff4444';
                ctx.fill();
                ctx.strokeStyle = '#fff';
                ctx.lineWidth = 1.5;
                ctx.stroke();
            }
        }
        
        function showNoSignal() {
            const hrElement = document.getElementById('hrValue');
            hrElement.textContent = '--';
            hrElement.className = 'hr-value no-signal';
            document.querySelector('.heart-icon').style.animationDuration = '';
        }
        
        function updateHeartRate() {
            fetch('/hr/history')
                .then(response => response.json())
                .then(data => {
                    const hrElement = document.getElementById('hrValue');
                    const hr = data.current || 0;
                    
                    if (hr > 0) {
                        hrElement.textContent = hr;
                        hrElement.className = 'hr-value ' + getZoneClass(hr);
                        
                        const heartIcon = document.querySelector('.heart-icon');
                        heartIcon.style.animationDuration = (60 / hr) + 's';
                    } else {
                        showNoSignal();
                    }
                    
                    hrHistory = data.history || [];
                    drawChart();
                })
                .catch(err => {
                    console.error('Error:', err);
                    showNoSignal();
                    hrHistory = [];
                    drawChart();
                });
        }
        
        drawChart();
        setInterval(updateHeartRate, 500);
        updateHeartRate();
        window.addEventListener('resize', drawChart);
    </script>
</body>
</html>'''


def start_web_server():
    """Start the web server for OBS in a separate thread."""
    OUTPUT_DIR.mkdir(exist_ok=True)
    
    with socketserver.TCPServer(("", WEB_PORT), OBSWebHandler) as httpd:
        print(f"🌐 Web server started at http://localhost:{WEB_PORT}")
        print(f"   OBS Browser Source URL: http://localhost:{WEB_PORT}/overlay")
        httpd.serve_forever()


async def main():
    print("=" * 60)
    print("  Garmin Fenix 6 Heart Rate Monitor for OBS (BLE)")
    print("=" * 60)
    print()
    
    # Create output directory
    OUTPUT_DIR.mkdir(exist_ok=True)
    
    # Initialize output files
    HR_TEXT_FILE.write_text("--")
    HR_JSON_FILE.write_text(json.dumps({"heart_rate": 0}))
    
    print("📁 Output files:")
    print(f"   Text: {HR_TEXT_FILE}")
    print(f"   JSON: {HR_JSON_FILE}")
    print()
    
    # Start web server in background thread
    web_thread = Thread(target=start_web_server, daemon=True)
    web_thread.start()
    
    print()
    
    # Start BLE monitoring with auto-reconnect
    await auto_reconnect_monitor()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n\n👋 Goodbye!")

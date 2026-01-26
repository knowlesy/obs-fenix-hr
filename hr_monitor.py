#!/usr/bin/env python3
"""
Garmin Fenix 6 Heart Rate Monitor for OBS
Reads heart rate via ANT+ and serves it for OBS display.
"""

import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from threading import Thread

# ANT+ imports
try:
    from openant.easy.node import Node
    from openant.easy.channel import Channel
    from openant.devices.heart_rate import HeartRate, HeartRateData
except ImportError:
    print("Error: openant library not found.")
    print("Install it with: pip install openant")
    sys.exit(1)

# Web server imports
from http.server import HTTPServer, SimpleHTTPRequestHandler
import socketserver

# Configuration
OUTPUT_DIR = Path(__file__).parent / "output"
HR_TEXT_FILE = OUTPUT_DIR / "heart_rate.txt"
HR_JSON_FILE = OUTPUT_DIR / "heart_rate.json"
WEB_PORT = 8765

# Global state
current_hr = 0
last_update = None


class HeartRateMonitor:
    """ANT+ Heart Rate Monitor using openant library."""
    
    def __init__(self, on_hr_update=None):
        self.on_hr_update = on_hr_update
        self.node = None
        self.hr_device = None
        
    def on_heart_rate_data(self, data: HeartRateData):
        """Callback when heart rate data is received."""
        global current_hr, last_update
        
        if data.heart_rate is not None and data.heart_rate > 0:
            current_hr = data.heart_rate
            last_update = datetime.now()
            
            print(f"❤️  Heart Rate: {current_hr} BPM")
            
            # Update output files
            self.update_output_files()
            
            if self.on_hr_update:
                self.on_hr_update(current_hr)
    
    def update_output_files(self):
        """Update text and JSON files with current HR."""
        OUTPUT_DIR.mkdir(exist_ok=True)
        
        # Write plain text file (for OBS Text source)
        HR_TEXT_FILE.write_text(f"{current_hr}")
        
        # Write JSON file (for advanced usage)
        data = {
            "heart_rate": current_hr,
            "timestamp": last_update.isoformat() if last_update else None,
            "unit": "BPM"
        }
        HR_JSON_FILE.write_text(json.dumps(data, indent=2))
    
    def start(self):
        """Start monitoring ANT+ heart rate."""
        print("🔍 Searching for ANT+ USB stick...")
        
        try:
            self.node = Node()
            self.node.start()
        except Exception as e:
            print(f"\n❌ Error: Could not find ANT+ USB stick!")
            print(f"   Details: {e}")
            print("\n📝 Troubleshooting:")
            print("   1. Make sure you have an ANT+ USB receiver connected")
            print("   2. Try a different USB port")
            print("   3. On macOS, you may need to install libusb:")
            print("      brew install libusb")
            print("   4. You may need to run with sudo the first time")
            return False
        
        print("✅ ANT+ USB stick found!")
        print("🔍 Searching for heart rate monitor...")
        print("   Make sure your Garmin Fenix 6 is broadcasting HR")
        print("   (Settings → Sensors → Heart Rate → Broadcast During Activity)")
        print()
        
        try:
            self.hr_device = HeartRate(self.node, device_id=0)  # 0 = search for any device
            self.hr_device.on_found = lambda: print("✅ Heart rate monitor found!")
            self.hr_device.on_device_data = self.on_heart_rate_data
            
            return True
        except Exception as e:
            print(f"❌ Error setting up heart rate channel: {e}")
            return False
    
    def stop(self):
        """Stop monitoring."""
        if self.hr_device:
            self.hr_device.close_channel()
        if self.node:
            self.node.stop()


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
            gap: 15px;
            padding: 20px 30px;
            background: rgba(0, 0, 0, 0.7);
            border-radius: 15px;
            border: 2px solid rgba(255, 255, 255, 0.2);
        }
        
        .heart-icon {
            font-size: 48px;
            animation: pulse 1s ease-in-out infinite;
        }
        
        @keyframes pulse {
            0%, 100% { transform: scale(1); }
            50% { transform: scale(1.1); }
        }
        
        .hr-display {
            display: flex;
            flex-direction: column;
        }
        
        .hr-value {
            font-size: 64px;
            font-weight: bold;
            color: #ff4444;
            text-shadow: 2px 2px 4px rgba(0, 0, 0, 0.5);
            line-height: 1;
        }
        
        .hr-unit {
            font-size: 20px;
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
    </style>
</head>
<body>
    <div class="hr-container">
        <div class="heart-icon">❤️</div>
        <div class="hr-display">
            <div class="hr-value" id="hrValue">--</div>
            <div class="hr-unit">BPM</div>
        </div>
    </div>
    
    <script>
        function getZoneClass(hr) {
            if (hr <= 0) return 'no-signal';
            if (hr < 100) return 'zone-rest';
            if (hr < 120) return 'zone-warm';
            if (hr < 140) return 'zone-fat-burn';
            if (hr < 160) return 'zone-cardio';
            if (hr < 180) return 'zone-hard';
            return 'zone-max';
        }
        
        function updateHeartRate() {
            fetch('/hr')
                .then(response => response.json())
                .then(data => {
                    const hrElement = document.getElementById('hrValue');
                    const hr = data.heart_rate || 0;
                    
                    if (hr > 0) {
                        hrElement.textContent = hr;
                        hrElement.className = 'hr-value ' + getZoneClass(hr);
                        
                        // Adjust animation speed based on HR
                        const heartIcon = document.querySelector('.heart-icon');
                        const duration = 60 / hr; // seconds per beat
                        heartIcon.style.animationDuration = duration + 's';
                    } else {
                        hrElement.textContent = '--';
                        hrElement.className = 'hr-value no-signal';
                    }
                })
                .catch(err => {
                    console.error('Error fetching HR:', err);
                });
        }
        
        // Update every 500ms
        setInterval(updateHeartRate, 500);
        updateHeartRate();
    </script>
</body>
</html>'''


def start_web_server():
    """Start the web server for OBS in a separate thread."""
    OUTPUT_DIR.mkdir(exist_ok=True)
    
    with socketserver.TCPServer(("", WEB_PORT), OBSWebHandler) as httpd:
        print(f"🌐 Web server started at http://localhost:{WEB_PORT}")
        print(f"   Use this URL as OBS Browser Source: http://localhost:{WEB_PORT}/overlay")
        httpd.serve_forever()


def main():
    print("=" * 60)
    print("  Garmin Fenix 6 Heart Rate Monitor for OBS")
    print("=" * 60)
    print()
    
    # Create output directory
    OUTPUT_DIR.mkdir(exist_ok=True)
    
    # Start web server in background thread
    web_thread = Thread(target=start_web_server, daemon=True)
    web_thread.start()
    
    # Initialize output files
    HR_TEXT_FILE.write_text("--")
    HR_JSON_FILE.write_text(json.dumps({"heart_rate": 0}))
    
    print()
    print("📁 Output files:")
    print(f"   Text file: {HR_TEXT_FILE}")
    print(f"   JSON file: {HR_JSON_FILE}")
    print()
    
    # Start HR monitor
    monitor = HeartRateMonitor()
    
    if not monitor.start():
        print("\n⚠️  Starting in demo mode (no ANT+ device)...")
        print("   The web server is still running for testing.")
        print()
        
        # Demo mode - simulate HR for testing
        try:
            import random
            while True:
                global current_hr, last_update
                current_hr = random.randint(60, 180)
                last_update = datetime.now()
                monitor.update_output_files()
                print(f"❤️  Demo HR: {current_hr} BPM")
                time.sleep(1)
        except KeyboardInterrupt:
            print("\n\n👋 Goodbye!")
            return
    
    print("\n✅ Monitoring started! Press Ctrl+C to stop.\n")
    
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n\n👋 Stopping monitor...")
        monitor.stop()
        print("Done!")


if __name__ == "__main__":
    main()

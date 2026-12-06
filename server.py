
import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
DATA_FILE = ROOT / "public" / "data" / "subway-stations.geojson"
SCRIPT = ROOT / "public" / "data" / "gtfs" / "public" / "calculate_connectivity.py"
STATIONS_OUTPUT = ROOT / "public" / "data" / "connectivity-stations.json"

FALLBACK_SECONDS = 180
PORT = int(os.environ.get("PORT", 8000))


def load_station_options():
    with DATA_FILE.open(encoding="utf-8") as file:
        data = json.load(file)

    options = []

    for feature in data["features"]:
        properties = feature.get("properties", {})

        if properties.get("division") == "SIR":
            continue

        gtfs_id = properties.get("gtfs_stop_id")
        if not gtfs_id:
            continue

        options.append({
            "id": str(gtfs_id),
            "name": properties.get("stop_name", "Unknown station"),
            "routes": properties.get("daytime_routes", ""),
            "borough": properties.get("borough", ""),
        })

    return sorted(options, key=lambda item: (
        item["name"].lower(),
        item["id"]
    ))


class APIHandler(BaseHTTPRequestHandler):

    def send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")

        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    
    def do_GET(self):
        path = urlsplit(self.path).path

        if path == "/healthz":
            self.send_json(200, {"status": "healthy"})
            return

        if path == "/api/stations":
            try:
                self.send_json(200, load_station_options())
            except Exception as error:
                self.send_json(500, {"error": str(error)})
            return

        self.send_json(404, {"error": "API endpoint not found"})


    def do_POST(self):
        if urlsplit(self.path).path != "/api/calculate":
            self.send_json(404, {"error": "API endpoint not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length))

            origin = str(payload.get("origin", ""))
            date = str(payload.get("date", ""))
            departure_time = str(payload.get("time", ""))

            valid_ids = {station["id"] for station in load_station_options()}

            if origin not in valid_ids:
                self.send_json(400, {"error": "Please select a valid starting station."})
                return

            if len(date) != 8 or not date.isdigit():
                self.send_json(400, {"error": "Please select a valid date."})
                return

            if len(departure_time) != 5:
                self.send_json(400, {"error": "Please select a valid departure time."})
                return

            departure_time = departure_time + ":00"

            command = [
                sys.executable,
                str(SCRIPT),
                "--origin", origin,
                "--date", date,
                "--time", departure_time,
                "--fallback-seconds", str(FALLBACK_SECONDS),
            ]

            print(
                f"\nCalculating connectivity: origin={origin}, "
                f"date={date}, time={departure_time}",
                flush=True
            )

            result = subprocess.run(
                command,
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=600,
            )

            if result.returncode != 0:
                print(result.stderr, flush=True)
                self.send_json(500, {
                    "error": "The routing calculation failed.",
                    "details": result.stderr[-5000:] or result.stdout[-5000:],
                })
                return

            with STATIONS_OUTPUT.open(encoding="utf-8") as file:
                connectivity = json.load(file)

            print("Calculation complete.", flush=True)
            self.send_json(200, connectivity)

        except subprocess.TimeoutExpired:
            self.send_json(504, {
                "error": "The calculation took too long. Please try again."
            })

        except Exception as error:
            self.send_json(500, {"error": str(error)})

    def log_message(self, format, *args):
        print(f"[API] {format % args}", flush=True)


if __name__ == "__main__":
    print(f"NYC Subway Connectivity API running on port {PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), APIHandler).serve_forever()

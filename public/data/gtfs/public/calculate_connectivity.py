
import csv
import json
import heapq
import argparse
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime
from itertools import count

# ============================================================
# SETTINGS
# ============================================================

parser = argparse.ArgumentParser(
    description="Calculate NYC subway connectivity."
)

parser.add_argument(
    "--origin",
    default="101",
    help="GTFS station ID for the starting station."
)

parser.add_argument(
    "--date",
    default="20261208",
    help="Travel date in YYYYMMDD format."
)

parser.add_argument(
    "--time",
    default="08:00:00",
    help="Departure time in HH:MM:SS format."
)

parser.add_argument(
    "--fallback-seconds",
    type=int,
    default=180,
    help="Provisional platform-change fallback in seconds."
)

args = parser.parse_args()

DATA_FOLDER = "public/data/gtfs"
STATIONS_FILE = "public/data/subway-stations.geojson"

STATIONS_OUTPUT = "public/data/connectivity-stations.json"
COMPLEXES_OUTPUT = "public/data/connectivity-complexes.json"

TEST_DATE = args.date
DEPARTURE_TIME = args.time
ORIGIN_STATION = args.origin

THRESHOLDS = [30, 45, 60]

EXPECTED_STATIONS = 472
EXPECTED_COMPLEXES = 424

PLATFORM_CHANGE_FALLBACK_SECONDS = args.fallback_seconds

# Validate settings
datetime.strptime(TEST_DATE, "%Y%m%d")
datetime.strptime(DEPARTURE_TIME, "%H:%M:%S")

if PLATFORM_CHANGE_FALLBACK_SECONDS < 0:
    raise ValueError("Fallback seconds cannot be negative.")

print("Selected origin GTFS ID:", ORIGIN_STATION)
print("Selected date:", TEST_DATE)
print("Selected departure:", DEPARTURE_TIME)
print("Platform-change fallback:", PLATFORM_CHANGE_FALLBACK_SECONDS)



# ============================================================
# HELPERS
# ============================================================

def load_csv(filename):
    with open(
        f"{DATA_FOLDER}/{filename}",
        newline="",
        encoding="utf-8-sig"
    ) as file:
        return list(csv.DictReader(file))


def time_to_seconds(value):
    hours, minutes, seconds = map(int, value.split(":"))
    return hours * 3600 + minutes * 60 + seconds


def seconds_to_time(value):
    hours = value // 3600
    minutes = (value % 3600) // 60
    return f"{hours:02d}:{minutes:02d}"


def make_result(metadata, arrival, start_time, journey=None, extra=None):
    if arrival is None:
        travel_seconds = None
        arrival_time = None
        travel_minutes = None
    else:
        travel_seconds = arrival - start_time
        arrival_time = seconds_to_time(arrival)
        travel_minutes = round(travel_seconds / 60, 1)

    result = {
        **metadata,
        "arrival_time": arrival_time,
        "travel_time_minutes": travel_minutes,
        "reachable_30": (
            travel_seconds is not None and travel_seconds <= 1800
        ),
        "reachable_45": (
            travel_seconds is not None and travel_seconds <= 2700
        ),
        "reachable_60": (
            travel_seconds is not None and travel_seconds <= 3600
        ),
        "journey": journey or []
    }

    if extra:
        result.update(extra)

    return result


# ============================================================
# 1. LOAD DATA
# ============================================================

print("Loading GTFS data...")

stops = load_csv("stops.txt")
trips = load_csv("trips.txt")
stop_times = load_csv("stop_times.txt")
transfers = load_csv("transfers.txt")
calendar = load_csv("calendar.txt")
calendar_dates = load_csv("calendar_dates.txt")
routes = load_csv("routes.txt")

with open(STATIONS_FILE, encoding="utf-8") as file:
    website_data = json.load(file)

print("GTFS data loaded.")


# ============================================================
# 2. ACTIVE SERVICES
# ============================================================

date = datetime.strptime(TEST_DATE, "%Y%m%d")
weekday = date.strftime("%A").lower()

active_services = set()

for service in calendar:
    if (
        service["start_date"] <= TEST_DATE <= service["end_date"]
        and service[weekday] == "1"
    ):
        active_services.add(service["service_id"])

for exception in calendar_dates:
    if exception["date"] == TEST_DATE:
        if exception["exception_type"] == "1":
            active_services.add(exception["service_id"])
        elif exception["exception_type"] == "2":
            active_services.discard(exception["service_id"])

print("Active services:", sorted(active_services))


# ============================================================
# 3. STOP AND PLATFORM INFORMATION
# ============================================================

stop_info = {}
platform_to_station = {}
station_names = {}
platforms_by_station = defaultdict(list)

for stop in stops:
    stop_id = stop["stop_id"]
    parent = stop["parent_station"]

    platform_to_station[stop_id] = parent if parent else stop_id
    stop_info[stop_id] = stop

    if stop["location_type"] == "1":
        station_names[stop_id] = stop["stop_name"]


def platform_name(stop_id):
    stop = stop_info.get(stop_id, {})
    return stop.get("stop_name") or stop_id


# ============================================================
# 4. WEBSITE STATION AND COMPLEX MAPPING
# ============================================================

gtfs_to_website = {}
website_station_info = {}
complex_info = {}

for feature in website_data["features"]:
    p = feature["properties"]

    if p.get("division") == "SIR":
        continue

    gtfs_id = str(p["gtfs_stop_id"])
    website_id = str(p["station_id"])
    complex_id = str(p["complex_id"])

    gtfs_to_website[gtfs_id] = website_id

    if website_id not in website_station_info:
        website_station_info[website_id] = {
            "station_id": website_id,
            "complex_id": complex_id,
            "name": p["stop_name"],
            "borough": p["borough"],
            "ada": p.get("ada"),
            "gtfs_station_ids": []
        }

    if gtfs_id not in website_station_info[website_id]["gtfs_station_ids"]:
        website_station_info[website_id]["gtfs_station_ids"].append(gtfs_id)

    if complex_id not in complex_info:
        complex_info[complex_id] = {
            "complex_id": complex_id,
            "station_ids": [],
            "station_names": [],
            "boroughs": [],
            "ada_statuses": []
        }

    c = complex_info[complex_id]

    if website_id not in c["station_ids"]:
        c["station_ids"].append(website_id)

    if p["stop_name"] not in c["station_names"]:
        c["station_names"].append(p["stop_name"])

    if p["borough"] not in c["boroughs"]:
        c["boroughs"].append(p["borough"])

    ada_entry = {
        "station_id": website_id,
        "ada": p.get("ada")
    }

    if ada_entry not in c["ada_statuses"]:
        c["ada_statuses"].append(ada_entry)


origin_website_id = gtfs_to_website.get(ORIGIN_STATION)

if origin_website_id is None:
    raise ValueError("Origin station not found in website data.")

total_stations = len(website_station_info)
total_complexes = len(complex_info)

print("Unique website stations:", total_stations)
print("Unique station complexes:", total_complexes)
print("Origin:", station_names.get(ORIGIN_STATION))


# ============================================================
# 5. ACTIVE TRIPS AND ROUTE NAMES
# ============================================================

active_trips = {}

for trip in trips:
    if trip["service_id"] not in active_services:
        continue

    if trip["route_id"] == "SI":
        continue

    active_trips[trip["trip_id"]] = trip

route_names = {
    route["route_id"]: route["route_short_name"]
    for route in routes
}

print("Active subway trips:", len(active_trips))


# ============================================================
# 6. BUILD PLATFORM-LEVEL TRIP SEQUENCES
# ============================================================

stops_by_trip = defaultdict(list)

for row in stop_times:
    trip_id = row["trip_id"]

    if trip_id not in active_trips:
        continue

    if not row["arrival_time"] or not row["departure_time"]:
        continue

    stop_id = row["stop_id"]
    parent_station = platform_to_station.get(stop_id)

    if parent_station is None:
        continue

    stops_by_trip[trip_id].append({
        "stop_id": stop_id,
        "station": parent_station,
        "arrival": time_to_seconds(row["arrival_time"]),
        "departure": time_to_seconds(row["departure_time"]),
        "sequence": int(row["stop_sequence"])
    })


trip_stops = {}
departures_by_platform = defaultdict(list)

for trip_id, sequence in stops_by_trip.items():
    sequence.sort(key=lambda x: x["sequence"])
    trip_stops[trip_id] = sequence

    for index, stop in enumerate(sequence):
        platform = stop["stop_id"]

        departures_by_platform[platform].append(
            (stop["departure"], trip_id, index)
        )


departure_times = {}

for platform, departures in departures_by_platform.items():
    departures.sort()

    departure_times[platform] = [
        item[0] for item in departures
    ]

    parent = platform_to_station[platform]

    if platform not in platforms_by_station[parent]:
        platforms_by_station[parent].append(platform)


print("Trips with timetable sequences:", len(trip_stops))
print("Platforms with departures:", len(departures_by_platform))


# ============================================================
# 7. TRANSFER RULES
# ============================================================

# Keep the original stop IDs in the transfer rules.
# This allows us to distinguish station-level rules
# from platform-specific rules.

transfer_rules = []

for transfer in transfers:
    if transfer["transfer_type"] != "2":
        continue

    if not transfer["min_transfer_time"]:
        continue

    source = transfer["from_stop_id"]
    destination = transfer["to_stop_id"]

    transfer_rules.append({
        "from": source,
        "to": destination,
        "seconds": int(transfer["min_transfer_time"])
    })


def get_transfer_option(arrival_platform, boarding_platform):
    """
    Returns:
        (seconds, method)

    Same platform:
        0 seconds.

    Explicit GTFS rule:
        Use the most specific matching rule.

    Same parent station, different platform:
        Explicit self-transfer rule if available.
        Otherwise use the provisional fallback.

    Different parent stations:
        Only allow an explicit GTFS transfer rule.
    """

    if arrival_platform == boarding_platform:
        return 0, "same_platform"

    arrival_parent = platform_to_station[arrival_platform]
    boarding_parent = platform_to_station[boarding_platform]

    # A GTFS station-level rule applies to its child platforms.
    matching_rules = []

    for rule in transfer_rules:
        source_matches = rule["from"] in {
            arrival_platform,
            arrival_parent
        }

        destination_matches = rule["to"] in {
            boarding_platform,
            boarding_parent
        }

        if source_matches and destination_matches:
            specificity = (
                int(rule["from"] == arrival_platform)
                + int(rule["to"] == boarding_platform)
            )

            matching_rules.append((
                specificity,
                rule["seconds"]
            ))

    if matching_rules:
        highest_specificity = max(
            item[0] for item in matching_rules
        )

        applicable = [
            seconds
            for specificity, seconds in matching_rules
            if specificity == highest_specificity
        ]

        return min(applicable), "explicit_gtfs_rule"

    if arrival_parent == boarding_parent:
        return (
            PLATFORM_CHANGE_FALLBACK_SECONDS,
            "fallback_platform_change"
        )

    # No explicit rule means this cross-station transfer
    # is not allowed by this model.
    return None


def get_candidate_boarding_platforms(arrival_platform):
    """
    Find platforms that can potentially be reached from
    the platform where the passenger has just arrived.

    Includes:
      - Other platforms within the same parent station.
      - Platforms named by explicit outgoing GTFS rules.
    """

    arrival_parent = platform_to_station[arrival_platform]

    candidates = set(
        platforms_by_station.get(arrival_parent, [])
    )

    for rule in transfer_rules:
        if rule["from"] not in {
            arrival_platform,
            arrival_parent
        }:
            continue

        target = rule["to"]

        # A target may be a parent station.
        if target in platforms_by_station:
            candidates.update(platforms_by_station[target])

        # Or it may be an individual platform.
        elif target in departures_by_platform:
            candidates.add(target)

    return [
        platform
        for platform in candidates
        if platform in departures_by_platform
    ]


print("Explicit transfer rules:", len(transfer_rules))
print(
    "Platforms with possible departures:",
    len(departures_by_platform)
)
print(
    "Platform-change fallback:",
    PLATFORM_CHANGE_FALLBACK_SECONDS,
    "seconds"
)


# ============================================================
# 8. PLATFORM-LEVEL TIME-DEPENDENT ROUTING
# ============================================================

print("\nCalculating reachable stations...")

start_time = time_to_seconds(DEPARTURE_TIME)

# Earliest arrival at each individual platform.
earliest_arrival = {}

# Predecessor information is stored by arrival platform.
predecessor = {}

# Priority queue:
# event type 0 = arrival at a platform
# event type 1 = ready to board at a platform
#
# A unique counter prevents Python from comparing event
# dictionaries when timestamps are identical.

queue = []
event_counter = count()


def push_event(event_time, event_type, payload):
    heapq.heappush(
        queue,
        (
            event_time,
            event_type,
            next(event_counter),
            payload
        )
    )


# Initial boarding: the passenger starts at the station,
# so they can board any platform there without a transfer.
origin_platforms = platforms_by_station.get(
    ORIGIN_STATION,
    []
)

if not origin_platforms:
    raise ValueError(
        "No timetable platforms found for the origin station."
    )

for platform in origin_platforms:
    push_event(
        start_time,
        1,
        {
            "boarding_platform": platform,
            "previous_arrival_platform": None,
            "previous_arrival_time": start_time,
            "transfer_seconds": 0,
            "transfer_method": "initial_boarding"
        }
    )


finalized_platforms = set()
processed_boarding_platforms = set()

while queue:
    current_time, event_type, _, payload = heapq.heappop(queue)

    # --------------------------------------------------------
    # ARRIVAL EVENT
    # --------------------------------------------------------

    if event_type == 0:
        arrival_platform = payload["platform"]

        if arrival_platform in finalized_platforms:
            continue

        if current_time != earliest_arrival.get(arrival_platform):
            continue

        finalized_platforms.add(arrival_platform)

        candidate_platforms = get_candidate_boarding_platforms(
            arrival_platform
        )

        for boarding_platform in candidate_platforms:
            option = get_transfer_option(
                arrival_platform,
                boarding_platform
            )

            if option is None:
                continue

            transfer_seconds, transfer_method = option

            ready_time = current_time + transfer_seconds

            push_event(
                ready_time,
                1,
                {
                    "boarding_platform": boarding_platform,
                    "previous_arrival_platform": arrival_platform,
                    "previous_arrival_time": current_time,
                    "transfer_seconds": transfer_seconds,
                    "transfer_method": transfer_method
                }
            )

    # --------------------------------------------------------
    # READY-TO-BOARD EVENT
    # --------------------------------------------------------

    else:
        boarding_platform = payload["boarding_platform"]

        # The earliest ready event at a platform dominates
        # later ready events for the same platform.
        if boarding_platform in processed_boarding_platforms:
            continue

        processed_boarding_platforms.add(boarding_platform)

        available = departures_by_platform.get(
            boarding_platform
        )

        if not available:
            continue

        times = departure_times[boarding_platform]

        first_index = bisect_left(times, current_time)

        for departure, trip_id, board_index in available[first_index:]:
            sequence = trip_stops[trip_id]

            board_stop = sequence[board_index]
            trip = active_trips[trip_id]

            # Follow the actual platform-level trip sequence.
            for downstream in sequence[board_index + 1:]:
                destination_platform = downstream["stop_id"]
                arrival = downstream["arrival"]

                if arrival < departure:
                    continue

                if arrival < start_time:
                    continue

                previous = earliest_arrival.get(
                    destination_platform
                )

                if previous is None or arrival < previous:
                    earliest_arrival[destination_platform] = arrival

                    predecessor[destination_platform] = {
                        "previous_arrival_platform": (
                            payload["previous_arrival_platform"]
                        ),
                        "previous_arrival_time": (
                            payload["previous_arrival_time"]
                        ),
                        "boarding_platform": boarding_platform,
                        "transfer_seconds": payload["transfer_seconds"],
                        "transfer_method": payload["transfer_method"],
                        "trip_id": trip_id,
                        "route_id": trip["route_id"],
                        "headsign": trip.get("trip_headsign", ""),
                        "board_stop_id": board_stop["stop_id"],
                        "departure": departure,
                        "alight_stop_id": destination_platform,
                        "arrival": arrival
                    }

                    push_event(
                        arrival,
                        0,
                        {"platform": destination_platform}
                    )


print("Routing calculation finished.")
print("Reachable platforms:", len(earliest_arrival))
print("Finalized platforms:", len(finalized_platforms))
print("Boarding platforms processed:", len(processed_boarding_platforms))


# ============================================================
# 9. RECONSTRUCT JOURNEYS
# ============================================================

def reconstruct_journey(destination_platform):
    if destination_platform in origin_platforms:
        return []

    legs = []
    current_platform = destination_platform
    visited = set()

    while True:
        if current_platform in visited:
            raise ValueError(
                "Cycle found while reconstructing journey."
            )

        visited.add(current_platform)

        leg = predecessor.get(current_platform)

        if leg is None:
            return []

        legs.append(leg)

        previous_platform = leg["previous_arrival_platform"]

        if previous_platform is None:
            break

        current_platform = previous_platform

    legs.reverse()

    journey = []

    for leg in legs:
        departure = leg["departure"]
        arrival = leg["arrival"]
        transfer_seconds = leg["transfer_seconds"]

        ready_time = (
            leg["previous_arrival_time"] + transfer_seconds
        )

        previous_platform = leg["previous_arrival_platform"]
        boarding_platform = leg["boarding_platform"]
        destination = leg["alight_stop_id"]

        previous_station = (
            platform_to_station[previous_platform]
            if previous_platform is not None
            else ORIGIN_STATION
        )

        boarding_station = platform_to_station[boarding_platform]
        arrival_station = platform_to_station[destination]

        journey.append({
            "from_station": station_names.get(
                previous_station,
                previous_station
            ),
            "boarding_station": station_names.get(
                boarding_station,
                boarding_station
            ),
            "transfer_seconds": transfer_seconds,
            "transfer_method": leg["transfer_method"],
            "waiting_seconds": max(
                0,
                departure - ready_time
            ),
            "route_id": leg["route_id"],
            "route": route_names.get(
                leg["route_id"],
                leg["route_id"]
            ),
            "headsign": leg["headsign"],
            "trip_id": leg["trip_id"],
            "board_stop_id": leg["board_stop_id"],
            "board_platform_name": platform_name(
                leg["board_stop_id"]
            ),
            "departure_time": seconds_to_time(departure),
            "alight_stop_id": leg["alight_stop_id"],
            "alight_platform_name": platform_name(
                leg["alight_stop_id"]
            ),
            "arrival_station": station_names.get(
                arrival_station,
                arrival_station
            ),
            "arrival_time": seconds_to_time(arrival),
            "ride_minutes": round(
                (arrival - departure) / 60,
                1
            )
        })

    return journey


# ============================================================
# 10. CONVERT PLATFORM RESULTS TO WEBSITE STATIONS
# ============================================================

best_station_arrival = {}
best_station_gtfs = {}
best_station_platform = {}

for platform, arrival in earliest_arrival.items():
    gtfs_station = platform_to_station[platform]
    website_id = gtfs_to_website.get(gtfs_station)

    if website_id is None:
        continue

    previous = best_station_arrival.get(website_id)

    if previous is None or arrival < previous:
        best_station_arrival[website_id] = arrival
        best_station_gtfs[website_id] = gtfs_station
        best_station_platform[website_id] = platform


# ============================================================
# 11. BUILD INDIVIDUAL STATION RESULTS
# ============================================================

station_results = []

for website_id, metadata in website_station_info.items():
    arrival = best_station_arrival.get(website_id)
    gtfs_station = best_station_gtfs.get(website_id)
    platform_id = best_station_platform.get(website_id)

    journey = (
        reconstruct_journey(platform_id)
        if platform_id is not None
        else []
    )

    station_results.append(
        make_result(
            metadata,
            arrival,
            start_time,
            journey=journey,
            extra={
                "arrival_gtfs_station_id": gtfs_station,
                "arrival_platform_stop_id": platform_id,
                "arrival_platform_name": (
                    platform_name(platform_id)
                    if platform_id else None
                )
            }
        )
    )


station_results.sort(
    key=lambda x: (
        x["travel_time_minutes"] is None,
        x["travel_time_minutes"] or float("inf")
    )
)


# ============================================================
# 12. BUILD STATION COMPLEX RESULTS
# ============================================================

best_complex_arrival = {}
best_complex_station = {}

for website_id, arrival in best_station_arrival.items():
    metadata = website_station_info[website_id]
    complex_id = metadata["complex_id"]

    previous = best_complex_arrival.get(complex_id)

    if previous is None or arrival < previous:
        best_complex_arrival[complex_id] = arrival
        best_complex_station[complex_id] = website_id


complex_results = []

for complex_id, metadata in complex_info.items():
    arrival = best_complex_arrival.get(complex_id)
    best_website_id = best_complex_station.get(complex_id)

    gtfs_station = (
        best_station_gtfs.get(best_website_id)
        if best_website_id is not None
        else None
    )

    platform_id = (
        best_station_platform.get(best_website_id)
        if best_website_id is not None
        else None
    )

    journey = (
        reconstruct_journey(platform_id)
        if platform_id is not None
        else []
    )

    complex_metadata = {
        **metadata,
        "name": " / ".join(metadata["station_names"])
    }

    complex_results.append(
        make_result(
            complex_metadata,
            arrival,
            start_time,
            journey=journey,
            extra={
                "arrival_station_id": best_website_id,
                "arrival_gtfs_station_id": gtfs_station,
                "arrival_platform_stop_id": platform_id,
                "arrival_platform_name": (
                    platform_name(platform_id)
                    if platform_id else None
                )
            }
        )
    )


complex_results.sort(
    key=lambda x: (
        x["travel_time_minutes"] is None,
        x["travel_time_minutes"] or float("inf")
    )
)


# ============================================================
# 13. SUMMARY
# ============================================================

def print_summary(results, label):
    print(f"\n{label}")
    print("=" * 45)

    for minutes in THRESHOLDS:
        reachable = sum(
            item["travel_time_minutes"] is not None
            and item["travel_time_minutes"] <= minutes
            for item in results
        )

        percentage = reachable / len(results) * 100

        print(
            f"Within {minutes} minutes: "
            f"{reachable} of {len(results)} "
            f"({percentage:.1f}%)"
        )


print("\n===================================")
print("SUBWAY CONNECTIVITY RESULTS")
print("===================================")

print("Origin:", station_names.get(ORIGIN_STATION))
print("Date:", TEST_DATE)
print("Departure:", DEPARTURE_TIME)

print_summary(station_results, "INDIVIDUAL STATIONS")
print_summary(complex_results, "STATION COMPLEXES")


# ============================================================
# 14. DOCUMENT METHODOLOGY
# ============================================================

methodology = {
    "routing_method": (
        "Time-dependent timetable routing using scheduled "
        "departures, platform-level trip sequences, and "
        "a priority queue."
    ),
    "platform_movements": (
        "Arrival and departure platforms are tracked separately. "
        "The model does not assume that all platforms within a "
        "station are interchangeable."
    ),
    "same_platform_connections": (
        "Boarding from the same GTFS platform stop ID as the "
        "arrival platform incurs zero additional transfer time."
    ),
    "explicit_transfers": (
        "GTFS transfer_type 2 minimum transfer times are applied. "
        "The most specific matching rule is preferred."
    ),
    "unlisted_platform_changes": (
        f"Platform changes within the same parent station without "
        f"an explicit matching rule use a provisional "
        f"{PLATFORM_CHANGE_FALLBACK_SECONDS}-second penalty."
    ),
    "unlisted_cross_station_transfers": (
        "Transfers between different parent stations are only "
        "allowed when an explicit GTFS transfer rule exists."
    ),
    "initial_boarding": (
        "The passenger may initially board any timetable platform "
        "at the origin station without a transfer penalty."
    ),
    "pathways_limitation": (
        "The supplied feed does not include pathways.txt. "
        "Exact internal walking routes, directions, and walking "
        "times therefore cannot be verified. The fallback is "
        "a modelling assumption, not a measured walking time."
    ),
    "destination_grouping": (
        "Individual station results are grouped by website "
        "station_id. Complex results use the earliest arrival "
        "among their component station IDs, grouped by complex_id."
    ),
    "journey_reconstruction": (
        "Each reachable destination includes the predecessor "
        "journey, route, trip, boarding platform, alighting "
        "platform, transfer time, transfer method, waiting time, "
        "and scheduled times."
    ),
    "staten_island_railway": "Excluded"
}


# ============================================================
# 15. SAVE OUTPUT FILES
# ============================================================

common_metadata = {
    "origin": station_names.get(ORIGIN_STATION),
    "origin_gtfs_id": ORIGIN_STATION,
    "origin_website_id": origin_website_id,
    "date": TEST_DATE,
    "departure_time": DEPARTURE_TIME,
    "thresholds_minutes": THRESHOLDS,
    "methodology": methodology
}

station_output = {
    **common_metadata,
    "total_destinations": total_stations,
    "reachable_destinations": len(best_station_arrival),
    "stations": station_results
}

complex_output = {
    **common_metadata,
    "total_destinations": total_complexes,
    "reachable_destinations": len(best_complex_arrival),
    "complexes": complex_results
}

with open(STATIONS_OUTPUT, "w", encoding="utf-8") as file:
    json.dump(station_output, file, indent=2)

with open(COMPLEXES_OUTPUT, "w", encoding="utf-8") as file:
    json.dump(complex_output, file, indent=2)


# ============================================================
# 16. FINAL VALIDATION
# ============================================================

print("\n===================================")
print("OUTPUT VALIDATION")
print("===================================")

print("Expected individual stations:", EXPECTED_STATIONS)
print("Actual individual stations:", len(station_results))

print("Expected station complexes:", EXPECTED_COMPLEXES)
print("Actual station complexes:", len(complex_results))

assert len(station_results) == EXPECTED_STATIONS, (
    "Station count does not match expected count."
)

assert len(complex_results) == EXPECTED_COMPLEXES, (
    "Complex count does not match expected count."
)

assert origin_website_id in best_station_arrival, (
    "Origin station is missing from the results."
)

print("\nSaved:", STATIONS_OUTPUT)
print("Saved:", COMPLEXES_OUTPUT)
print("Calculation complete.")

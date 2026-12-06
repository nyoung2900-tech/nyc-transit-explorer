
import csv
import json
from collections import defaultdict

DATA_FOLDER = "public/data/gtfs"

# Read subway route colours
route_colours = {}

with open(f"{DATA_FOLDER}/routes.txt", newline="", encoding="utf-8-sig") as file:
    for row in csv.DictReader(file):
        route_id = row["route_id"]
        colour = row.get("route_color", "808080")

        route_colours[route_id] = f"#{colour}"

# Connect trips to their route IDs
trip_routes = {}

with open(f"{DATA_FOLDER}/trips.txt", newline="", encoding="utf-8-sig") as file:
    for row in csv.DictReader(file):
        trip_routes[row["trip_id"]] = row["route_id"]

# Collect shape coordinates
shapes = defaultdict(list)

with open(f"{DATA_FOLDER}/shapes.txt", newline="", encoding="utf-8-sig") as file:
    for row in csv.DictReader(file):
        shape_id = row["shape_id"]

        latitude = float(row["shape_pt_lat"])
        longitude = float(row["shape_pt_lon"])
        sequence = int(row["shape_pt_sequence"])

        shapes[shape_id].append((sequence, longitude, latitude))

# Associate each shape with its route
shape_routes = defaultdict(set)

with open(f"{DATA_FOLDER}/trips.txt", newline="", encoding="utf-8-sig") as file:
    for row in csv.DictReader(file):
        shape_id = row.get("shape_id")
        route_id = row.get("route_id")

        if shape_id and route_id:
            shape_routes[shape_id].add(route_id)

# Build GeoJSON features
features = []

for shape_id, points in shapes.items():
    points.sort(key=lambda point: point[0])

    coordinates = [
        [longitude, latitude]
        for sequence, longitude, latitude in points
    ]

    for route_id in shape_routes[shape_id]:
        features.append({
            "type": "Feature",
            "properties": {
                "route": route_id,
                "colour": route_colours.get(route_id, "#808080")
            },
            "geometry": {
                "type": "LineString",
                "coordinates": coordinates
            }
        })

geojson = {
    "type": "FeatureCollection",
    "features": features
}

with open("public/data/subway-routes.geojson", "w", encoding="utf-8") as file:
    json.dump(geojson, file)

print(f"Created GeoJSON with {len(features)} route segments.")

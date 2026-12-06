
import {
  MapContainer,
  TileLayer,
  ZoomControl,
  GeoJSON,
} from "react-leaflet";

import { useEffect, useMemo, useState } from "react";
import "leaflet/dist/leaflet.css";
import "./App.css";
import L from "leaflet";

const BOROUGH_NAMES = {
  M: "Manhattan",
  Bk: "Brooklyn",
  Q: "Queens",
  Bx: "The Bronx",
  SI: "Staten Island",
};

const ADA_LABELS = {
  "0": "Not ADA accessible",
  "1": "Fully ADA accessible",
  "2": "Partially ADA accessible",
};

const ROUTE_COLORS = {
  "1": "#EE352E", "2": "#EE352E", "3": "#EE352E",
  "4": "#00933C", "5": "#00933C", "6": "#00933C",
  A: "#0039A6", C: "#0039A6", E: "#0039A6",
  B: "#FF6319", D: "#FF6319", F: "#FF6319", M: "#FF6319",
  N: "#FCCC0A", Q: "#FCCC0A", R: "#FCCC0A", W: "#FCCC0A",
  G: "#6CBE45",
  J: "#996633", Z: "#996633",
  L: "#A7A9AC",
  "7": "#B933AD",
  S: "#808183",
};

const TIME_COLORS = {
  quick: "#239B72",
  medium: "#E5AA42",
  slow: "#D9534F",
  beyond: "#737B89",
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#039;",
  })[character]);
}

function getTravelColor(minutes) {
  if (minutes == null || !Number.isFinite(Number(minutes))) {
    return TIME_COLORS.beyond;
  }

  const time = Number(minutes);

  if (time <= 30) return TIME_COLORS.quick;
  if (time <= 45) return TIME_COLORS.medium;
  if (time <= 60) return TIME_COLORS.slow;

  return TIME_COLORS.beyond;
}

function formatTime(value) {
  if (!value) return "—";

  const [hours, minutes] = value.split(":").map(Number);
  const suffix = hours >= 12 ? "PM" : "AM";
  const displayHour = hours % 12 || 12;

  return `${displayHour}:${String(minutes).padStart(2, "0")} ${suffix}`;
}

function formatDate(value) {
  if (!value || value.length !== 8) return "";

  return new Date(
    `${value.slice(0, 4)}-${value.slice(4, 6)}-${value.slice(6, 8)}T12:00:00`
  ).toLocaleDateString("en-US", {
    weekday: "long",
    month: "long",
    day: "numeric",
    year: "numeric",
  });
}

function dateForInput(value) {
  if (!value || value.length !== 8) return "";

  return `${value.slice(0, 4)}-${value.slice(4, 6)}-${value.slice(6, 8)}`;
}

function dateForAPI(value) {
  return value.replaceAll("-", "");
}

function App() {
  const [subwayData, setSubwayData] = useState(null);
  const [routeData, setRouteData] = useState(null);
  const [connectivityData, setConnectivityData] = useState(null);
  const [stationOptions, setStationOptions] = useState([]);

  const [selectedOrigin, setSelectedOrigin] = useState("");
  const [selectedDate, setSelectedDate] = useState("");
  const [selectedTime, setSelectedTime] = useState("08:00");
  
  const [stationSearch, setStationSearch] = useState("");
  
  const [loading, setLoading] = useState(true);
  const [calculating, setCalculating] = useState(false);
  const [error, setError] = useState("");
  const [calculationMessage, setCalculationMessage] = useState("");

  useEffect(() => {
    async function loadData() {
      try {
        const [stationsResponse, routesResponse, connectivityResponse, optionsResponse] =
          await Promise.all([
            fetch("/data/subway-stations.geojson"),
            fetch("/data/subway-routes.geojson"),
            fetch("/data/connectivity-stations.json"),
            fetch(`${import.meta.env.VITE_API_URL || ""}/api/stations`),
          ]);

        if (
          !stationsResponse.ok ||
          !routesResponse.ok ||
          !connectivityResponse.ok ||
          !optionsResponse.ok
        ) {
          throw new Error(
            "Could not load the website data or station list. Make sure both servers are running."
          );
        }

        const [
          stations,
          routes,
          connectivity,
          options,
        ] = await Promise.all([
          stationsResponse.json(),
          routesResponse.json(),
          connectivityResponse.json(),
          optionsResponse.json(),
        ]);

        setSubwayData(stations);
        setRouteData(routes);
        setConnectivityData(connectivity);
        setStationOptions(options);

        setSelectedOrigin(String(connectivity.origin_gtfs_id || "101"));
        setSelectedDate(dateForInput(connectivity.date || "20261208"));
        setSelectedTime((connectivity.departure_time || "08:00:00").slice(0, 5));
      } catch (err) {
        console.error("Error loading website data:", err);
        setError(err.message);
      } finally {
        setLoading(false);
      }
    }

    loadData();
  }, []);

  const uniqueStations = useMemo(() => {
    if (!subwayData) return [];

    return Array.from(
      new Map(
        subwayData.features
          .filter((feature) => feature.properties?.division !== "SIR")
          .map((feature) => [
            String(feature.properties?.station_id),
            feature,
          ])
      ).values()
    );
  }, [subwayData]);

  const connectivityByStation = useMemo(() => {
    return new Map(
      (connectivityData?.stations ?? []).map((station) => [
        String(station.station_id),
        station,
      ])
    );
  }, [connectivityData]);

  const connectivityStats = useMemo(() => {
    if (!connectivityData) return null;

    const stations = connectivityData.stations || [];

    return {
      total: connectivityData.total_destinations || stations.length,
      within30: stations.filter((station) => station.reachable_30).length,
      within45: stations.filter((station) => station.reachable_45).length,
      within60: stations.filter((station) => station.reachable_60).length,
    };
  }, [connectivityData]);

  const accessibilityStats = useMemo(() => {
    if (!subwayData) return null;

    const stats = {
      total: uniqueStations.length,
      fullyAccessible: 0,
      partiallyAccessible: 0,
      notAccessible: 0,
      unknown: 0,
      boroughs: {},
    };

    Object.values(BOROUGH_NAMES).forEach((borough) => {
      stats.boroughs[borough] = { total: 0, accessible: 0 };
    });

    uniqueStations.forEach((feature) => {
      const properties = feature.properties || {};
      const ada = String(properties.ada ?? "");

      if (ada === "1") stats.fullyAccessible++;
      else if (ada === "2") stats.partiallyAccessible++;
      else if (ada === "0") stats.notAccessible++;
      else stats.unknown++;

      const borough = BOROUGH_NAMES[properties.borough];

      if (borough) {
        stats.boroughs[borough].total++;

        if (ada === "1") {
          stats.boroughs[borough].accessible++;
        }
      }
    });

    return stats;
  }, [subwayData, uniqueStations]);

  const formattedDate = connectivityData
    ? formatDate(connectivityData.date)
    : "";

  const selectedStation = stationOptions.find(
    (station) => station.id === selectedOrigin
  );

  async function handleUpdateAnalysis(event) {
    event.preventDefault();

    if (!selectedOrigin || !selectedDate || !selectedTime) {
      setError("Please choose a starting station, date and departure time.");
      return;
    }

    setCalculating(true);
    setError("");
    setCalculationMessage("Calculating new subway journeys...");

    try {
      const response = await fetch(`${import.meta.env.VITE_API_URL || ""}/api/calculate`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          origin: selectedOrigin,
          date: dateForAPI(selectedDate),
          time: selectedTime,
        }),
      });

      const result = await response.json();

      if (!response.ok) {
        throw new Error(
          result.details
            ? `${result.error}: ${result.details}`
            : result.error || "The calculation failed."
        );
      }

      setConnectivityData(result);
      setCalculationMessage("Analysis updated successfully.");
    } catch (err) {
      console.error("Calculation error:", err);
      setError(err.message);
      setCalculationMessage("");
    } finally {
      setCalculating(false);
    }
  }

  const routeLegend = [
    "1", "2", "3", "4", "5", "6", "7",
    "A", "B", "C", "D", "E", "F", "G",
    "J", "L", "M", "N", "Q", "R", "S", "W", "Z",
  ];

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <div className="logo subway-logo">
            🚇
          </div>
          <div className="brand-copy">
            <h1>NYC Subway</h1>
            <p>CONNECTIVITY EXPLORER</p>
          </div>
        </div>

        <div className="header-right">
          <span className="header-project-label">
            INDEPENDENT TRANSIT RESEARCH
          </span>
          <span className="development-status">
            <span className="status-dot"></span>
            BETA
          </span>
        </div>
      </header>

      <div className="dashboard">
        <aside className="sidebar">
          <div className="sidebar-intro">
            <span className="sidebar-eyebrow">THE NEW YORK CITY SUBWAY</span>
            <h2>How connected is your city?</h2>
            <p>
              Explore how long it takes to travel across New York City by
              subway, and understand how access differs across the network.
            </p>
          </div>

          <div className="sidebar-divider"></div>

          <div className="sidebar-section journey-settings">
            <span className="sidebar-section-title">JOURNEY SETTINGS</span>

            <form className="journey-form" onSubmit={handleUpdateAnalysis}>
              <label htmlFor="origin-select">Starting station</label>
              <div className="station-selector">
                <input
                  type="text"
                  className="station-search"
                  placeholder="Search for a station..."
                  value={stationSearch}
                  onChange={(event) => setStationSearch(event.target.value)}
                  disabled={loading || calculating}
                />

                <select
                  id="origin-select"
                  value={selectedOrigin}
                  onChange={(event) => setSelectedOrigin(event.target.value)}
                  disabled={loading || calculating}
                >
                  {stationOptions
                    .filter((station) => {
                      const search = stationSearch.toLowerCase();

                      return (
                        station.name.toLowerCase().includes(search) ||
                        (station.routes || "").toLowerCase().includes(search) ||
                        (station.borough || "").toLowerCase().includes(search)
                      );
                    })
                    .map((station) => (
                      <option key={station.id} value={station.id}>
                        {station.name} — {station.routes || "Subway"} ({station.borough})
                      </option>
                    ))}
                </select>
              </div>

              <label htmlFor="date-select">Travel date</label>
              <input
                id="date-select"
                type="date"
                value={selectedDate}
                onChange={(event) => setSelectedDate(event.target.value)}
                disabled={loading || calculating}
              />

              <label htmlFor="time-select">Departure time</label>
              <input
                id="time-select"
                type="time"
                value={selectedTime}
                onChange={(event) => setSelectedTime(event.target.value)}
                disabled={loading || calculating}
              />

              <button
                className="update-button"
                type="submit"
                disabled={loading || calculating || !stationOptions.length}
              >
                {calculating ? "Calculating..." : "Update Analysis"}
              </button>

              {calculating && (
                <div className="calculation-status">
                  <span className="loading-spinner"></span>
                  <span>This may take a little while.</span>
                </div>
              )}

              {calculationMessage && !calculating && (
                <p className="calculation-success">{calculationMessage}</p>
              )}

              {error && (
                <p className="calculation-error">{error}</p>
              )}
            </form>

            <div className="current-settings">
              <div className="setting-item">
                <span>Current starting station</span>
                <strong>{connectivityData?.origin || "Loading..."}</strong>
              </div>

              <div className="setting-item">
                <span>Current departure</span>
                <strong>{formatTime(connectivityData?.departure_time)}</strong>
              </div>

              <div className="setting-item">
                <span>Service day</span>
                <strong>
                  {formattedDate ? formattedDate.split(",")[0] : "Loading..."}
                </strong>
              </div>
            </div>
          </div>

          <div className="sidebar-section">
            <span className="sidebar-section-title">TRAVEL TIME KEY</span>

            <div className="sidebar-key">
              <span style={{ background: TIME_COLORS.quick }}></span>
              <div><strong>0–30 minutes</strong><small>Quick access</small></div>
            </div>

            <div className="sidebar-key">
              <span style={{ background: TIME_COLORS.medium }}></span>
              <div><strong>30–45 minutes</strong><small>Moderate journey</small></div>
            </div>

            <div className="sidebar-key">
              <span style={{ background: TIME_COLORS.slow }}></span>
              <div><strong>45–60 minutes</strong><small>Longer journey</small></div>
            </div>

            <div className="sidebar-key">
              <span style={{ background: TIME_COLORS.beyond }}></span>
              <div><strong>Over 60 minutes</strong><small>Or no result available</small></div>
            </div>
          </div>

          <div className="sidebar-bottom">
            <strong>ABOUT THE PROJECT</strong>
            <p>
              An independent exploration of public transportation,
              connectivity and accessibility across New York City.
            </p>
            <span>NYC SUBWAY CONNECTIVITY EXPLORER · 2026</span>
          </div>
        </aside>

        <main className="main-content">
          <div className="page-heading">
            <div>
              <span className="eyebrow">NETWORK OVERVIEW</span>
              <h2>Explore Subway Connectivity</h2>
              <p>
                How easily can you reach the rest of New York City by subway?
              </p>
            </div>

            <div className="analysis-date">
              <span>ANALYSIS DATE</span>
              <strong>{formattedDate || "Loading..."}</strong>
            </div>
          </div>

          {loading && (
            <div className="message-panel">
              Loading subway and travel-time data...
            </div>
          )}

          {!loading && error && !connectivityData && (
            <div className="message-panel error-panel">
              Could not load the analysis data: {error}
              <br />
              Check that both the website and Python servers are running.
            </div>
          )}

          {!loading && connectivityData && (
            <>
              <section className="stats-grid">
                <div className="stat-card">
                  <div className="stat-label">STATIONS ANALYSED</div>
                  <div className="stat-value">{connectivityStats?.total ?? "—"}</div>
                  <div className="stat-description">NYC subway stations</div>
                </div>

                <div className="stat-card stat-card-green">
                  <div className="stat-label">WITHIN 30 MINUTES</div>
                  <div className="stat-value">{connectivityStats?.within30 ?? "—"}</div>
                  <div className="stat-description">
                    {connectivityStats
                      ? `${((connectivityStats.within30 / connectivityStats.total) * 100).toFixed(1)}% of stations`
                      : ""}
                  </div>
                </div>

                <div className="stat-card stat-card-amber">
                  <div className="stat-label">WITHIN 45 MINUTES</div>
                  <div className="stat-value">{connectivityStats?.within45 ?? "—"}</div>
                  <div className="stat-description">
                    {connectivityStats
                      ? `${((connectivityStats.within45 / connectivityStats.total) * 100).toFixed(1)}% of stations`
                      : ""}
                  </div>
                </div>

                <div className="stat-card stat-card-red">
                  <div className="stat-label">WITHIN 60 MINUTES</div>
                  <div className="stat-value">{connectivityStats?.within60 ?? "—"}</div>
                  <div className="stat-description">
                    {connectivityStats
                      ? `${((connectivityStats.within60 / connectivityStats.total) * 100).toFixed(1)}% of stations`
                      : ""}
                  </div>
                </div>
              </section>

              <section className="map-panel">
                <div className="panel-heading">
                  <div>
                    <span className="eyebrow">INTERACTIVE NETWORK MAP</span>
                    <h3>Travel Time Across NYC</h3>
                    <p>
                      Select any station to see its journey from the starting station.
                    </p>
                  </div>
                  <div className="map-data-label">MTA SUBWAY</div>
                </div>

                <div className="map-legend">
                  <strong>JOURNEY TIME</strong>
                  <span><i style={{ background: TIME_COLORS.quick }}></i> 0–30 min</span>
                  <span><i style={{ background: TIME_COLORS.medium }}></i> 30–45 min</span>
                  <span><i style={{ background: TIME_COLORS.slow }}></i> 45–60 min</span>
                  <span><i style={{ background: TIME_COLORS.beyond }}></i> Over 60 min</span>
                </div>

                <div className="map-container">
                  <MapContainer
                    center={[40.7128, -74.006]}
                    zoom={11}
                    scrollWheelZoom={true}
                    zoomControl={false}
                    className="map"
                  >
                    <TileLayer
                      attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
                      url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                    />

                    {routeData && (
                      <GeoJSON
                        data={{
                          ...routeData,
                          features: routeData.features.filter(
                            (feature) => feature.properties?.route !== "SI"
                          ),
                        }}
                        
                        style={(feature) => ({
                          color: feature.properties?.colour || "#777777",
                          weight: 3,
                          opacity: 0.85,
                        })}
                      />
                    )}

                    {subwayData && (
                      <GeoJSON
                        key={`${connectivityData.origin_gtfs_id}-${connectivityData.date}-${connectivityData.departure_time}`}
                        data={{
                          ...subwayData,
                          features: uniqueStations,
                        }}
                        pointToLayer={(feature, latlng) => {
                          const stationId = String(feature.properties?.station_id);
                          const station = connectivityByStation.get(stationId);

                          const isOrigin =
                            stationId === String(connectivityData?.origin_website_id);

                          return L.circleMarker(latlng, {
                            radius: isOrigin ? 10 : 5,
                            color: isOrigin ? "#ffffff" : "#ffffff",
                            weight: isOrigin ? 3 : 1.2,
                            fillColor: isOrigin
                              ? "#0039A6"
                              : getTravelColor(station?.travel_time_minutes),
                            fillOpacity: 1,
                          });
                        }}
                        onEachFeature={(feature, layer) => {
                          const properties = feature.properties || {};
                          const station = connectivityByStation.get(
                            String(properties.station_id)
                          );

                          const name = escapeHtml(
                            properties.stop_name || station?.name || "Unknown station"
                          );

                          const borough = escapeHtml(
                            BOROUGH_NAMES[properties.borough] || "Unknown borough"
                          );

                          const travelTime = station?.travel_time_minutes;
                          const arrivalTime = station?.arrival_time || "Unavailable";
                          const adaStatus =
                            ADA_LABELS[String(properties.ada)] || "Not available";

                          const routes = String(properties.daytime_routes || "")
                            .split(/[,\s]+/)
                            .filter(Boolean);

                          const routeBadges = routes.map((route) => {
                            const color = ROUTE_COLORS[route] || "#808183";
                            const textColor = ["N", "Q", "R", "W"].includes(route)
                              ? "#222222"
                              : "#ffffff";

                            return `
                              <span style="
                                background:${color};
                                color:${textColor};
                                width:27px;
                                height:27px;
                                border-radius:50%;
                                display:inline-flex;
                                align-items:center;
                                justify-content:center;
                                font-size:12px;
                                font-weight:bold;
                                margin:2px;
                              ">${escapeHtml(route)}</span>
                            `;
                          }).join("");

                          const timeColor = getTravelColor(travelTime);
                          const journeyText = travelTime != null
                            ? `${Number(travelTime).toFixed(1)} minutes`
                            : "No journey result";

                          layer.bindPopup(`
                            <div style="min-width:220px;font-family:Arial,sans-serif;">
                              <h3 style="margin:0 0 5px;font-size:16px;">${name}</h3>
                              <p style="margin:0;color:#64748b;font-size:12px;">${borough}</p>

                              <div style="
                                margin:13px 0;
                                padding:12px;
                                background:#f1f5f9;
                                border-left:4px solid ${timeColor};
                                border-radius:4px;
                              ">
                                <div style="font-size:10px;font-weight:bold;color:#64748b;">
                                  JOURNEY TIME
                                </div>
                                <strong style="font-size:21px;color:#172b4d;">
                                  ${journeyText}
                                </strong>
                                <div style="font-size:12px;color:#64748b;margin-top:3px;">
                                  Arrival: ${escapeHtml(arrivalTime)}
                                </div>
                              </div>

                              <div style="font-size:11px;font-weight:bold;margin-bottom:7px;">
                                TRAIN LINES
                              </div>
                              <div style="display:flex;flex-wrap:wrap;">
                                ${routeBadges || "Not available"}
                              </div>

                              <hr style="border:0;border-top:1px solid #e5e7eb;margin:12px 0;" />

                              <div style="font-size:11px;font-weight:bold;">ACCESSIBILITY</div>
                              <p style="font-size:12px;margin:5px 0 0;">
                                ${escapeHtml(adaStatus)}
                              </p>
                            </div>
                          `);
                        }}
                      />
                    )}

                    <ZoomControl position="bottomright" />
                  </MapContainer>
                </div>

                <div className="map-footer">
                  <span>Origin: {connectivityData.origin}</span>
                  <span>Departure: {formatTime(connectivityData.departure_time)}</span>
                  <span>{connectivityStats?.total ?? 472} stations analysed</span>
                </div>
              </section>

              <section className="content-section">
                <div className="section-heading">
                  <span className="eyebrow">ACCESS TO THE NETWORK</span>
                  <h2>Subway Accessibility</h2>
                  <p>
                    The availability of accessible stations is another
                    important part of understanding equitable transit access.
                  </p>
                </div>

                <div className="stats-grid accessibility-stats">
                  <div className="stat-card">
                    <div className="stat-label">FULLY ACCESSIBLE</div>
                    <div className="stat-value">
                      {accessibilityStats?.fullyAccessible ?? "—"}
                    </div>
                  </div>

                  <div className="stat-card">
                    <div className="stat-label">PARTIALLY ACCESSIBLE</div>
                    <div className="stat-value">
                      {accessibilityStats?.partiallyAccessible ?? "—"}
                    </div>
                  </div>

                  <div className="stat-card">
                    <div className="stat-label">NOT ACCESSIBLE</div>
                    <div className="stat-value">
                      {accessibilityStats?.notAccessible ?? "—"}
                    </div>
                  </div>
                </div>

                <div className="borough-panel">
                  <h3>Fully Accessible Stations by Borough</h3>

                  <div className="borough-chart">
                    {Object.entries(accessibilityStats?.boroughs ?? {})
                      .filter(([borough]) => borough !== "Staten Island" && borough !== "S")
                      .map(
                      ([borough, stats]) => {
                        const percentage = stats.total > 0
                          ? (stats.accessible / stats.total) * 100
                          : 0;

                        return (
                          <div className="borough-row" key={borough}>
                            <div className="borough-label">
                              <span>{borough}</span>
                              <strong>{percentage.toFixed(1)}%</strong>
                            </div>
                            <div className="borough-bar-background">
                              <div
                                className="borough-bar"
                                style={{ width: `${percentage}%` }}
                              ></div>
                            </div>
                            <small>
                              {stats.accessible} of {stats.total} stations
                            </small>
                          </div>
                        );
                      }
                    )}
                  </div>
                </div>
              </section>

              <section className="methodology-note">
                <strong>ABOUT THESE RESULTS</strong>
                <p>
                  Travel times are calculated using MTA scheduled service for
                  the selected date and departure time. The current model uses
                  a provisional 180-second fallback for certain platform
                  changes where the GTFS feed does not specify a transfer time.
                  Actual walking times within stations may differ.
                </p>
              </section>
            </>
          )}

          <footer className="page-footer">
            <span>NYC SUBWAY CONNECTIVITY EXPLORER</span>
            <span>Independent research project · 2026</span>
          </footer>
        </main>
      </div>
    </div>
  );
}

export default App;

"""Central configuration for the Sawmill Branch tracker."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("SAWMILL_DB", ROOT / "data" / "sawmill_history.db"))
WEB_DATA_PATH = Path(os.environ.get("SAWMILL_WEB_DATA", ROOT / "web" / "site_data.json"))

# --- USGS ---
USGS_IV_URL = "https://waterservices.usgs.gov/nwis/iv/"
STAGE_SITE = "0217208135"        # Sawmill Branch at Ashley Drive in Summerville, SC
STAGE_PARAM = "00065"            # Gage height, in ft
RAIN_SITE = "330239080123800"    # Local Summerville precipitation station
RAIN_PARAM = "00045"             # Precipitation, in inch

# --- NWS / Weather ---
NWS_POINTS_URL = "https://api.weather.gov/points/33.063,-80.279"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
LAT_LON = (33.0185, -80.1756)    # Summerville, SC

# --- Ingestion behavior ---
DEFAULT_BACKFILL_START = "2023-05-01"
CHUNK_DAYS = 30
FREQ = "15min"
NO_DATA_SENTINEL = -999999.0
REQUEST_TIMEOUT_S = 60
MAX_RETRIES = 6
SYNC_LOOKBACK_HOURS = 6          # re-fetch recent rows so provisional values get refreshed

# User contact (required by NWS api.weather.gov)
USER_AGENT = "sawmill-branch-tracker/0.4 (alexescott00@gmail.com)"

# --- Dashboard & thresholds ---
LOCAL_TZ = "America/New_York"
CACHE_TTL_S = 900                 # 15 minutes
STALE_AFTER_MIN = 60              # warn if newest reading is older than this

# Normal baseflow range (ft). Used as a fallback until enough history exists.
BASEFLOW_RANGE_FT = (2.9, 3.2)

# Rate-of-change flags (ft/hr)
FLASH_RISE_FT_HR = 0.40
RECEDING_FT_HR = -0.15

# --- Trail & Canal Geometry at Ashley Drive (USGS 0217208135) ---
TRAIL_LOW_SPOT_FT = 10.5          # low trail sections begin puddling
TRAIL_OVERTOP_FT = 11.3           # low trail sections submerged
BANK_TOP_FT = 12.5                # upper bank / main paved trail corridor ceiling
CHANNEL_BED_FT = 1.5              # channel bottom, in gage-height ft (30.5 ft NAVD88)
CHANNEL_BOTTOM_WIDTH_FT = 12.0    # trapezoidal canal bottom width at Ashley Dr
CHANNEL_SIDE_SLOPE = 2.0          # horizontal run per 1 ft of rise

# --- Local Stage-to-Velocity Rating Curve (Manning's Open-Channel Formula) ---
# V (ft/s) = MANNING_K * (Hydraulic_Radius_ft ** (2/3))
# Default K = (1.486 / n) * sqrt(S) using n=0.032 (grass/earth canal) and S=0.0007 (~3.7 ft/mi) -> K ≈ 1.23
# Update MANNING_K via `python calibrate_velocity.py` after timing a float under Ashley Dr bridge!
MANNING_K = float(os.environ.get("SAWMILL_MANNING_K", "1.23"))
MANNING_CALIBRATED = os.environ.get("SAWMILL_MANNING_CALIBRATED", "false").lower() == "true"

from datetime import datetime, timedelta
from db_config import get_collection
from pymongo import DESCENDING


def _ensure_dt(ts):
    """Convert ISO string timestamps to datetime or pass through if already datetime."""
    if ts is None:
        return None
    if isinstance(ts, datetime):
        return ts
    try:
        return datetime.fromisoformat(ts)
    except Exception:
        return None


def add_reading(reading):
    """Add a reading to MongoDB.

    Behavior:
    - Store timestamp as a BSON datetime (Python datetime).
    - Skip storing pure zero-power samples to save space, but always upsert
      the lightweight `latest_status` document so current usage stays accurate.
    - If `reading` contains `force_store` or `state_change` True, the reading
      will be stored even if power_watts == 0.
    """
    try:
        collection = get_collection()
        if collection is None:
            print("Failed to connect to MongoDB collection")
            return None

        # normalize timestamp to datetime
        ts = reading.get("timestamp")
        dt = _ensure_dt(ts) or datetime.now()
        reading["timestamp"] = dt

        pw = reading.get("power_watts", 0)
        force = reading.get("force_store", False)
        state_change = reading.get("state_change", False)

        # upsert latest_status collection (keep current state cheaply)
        try:
            status_col = collection.database["latest_status"]
            status_col.update_one(
                {"appliance_id": reading["appliance_id"]},
                {"$set": {
                    "appliance_id": reading["appliance_id"],
                    "power_watts": pw,
                    "timestamp": dt
                }},
                upsert=True,
            )
        except Exception as e:
            print(f"Warning: failed to upsert latest_status: {e}")

        # Skip storing pure zero-power telemetry unless forced or state change
        if pw == 0 and not (force or state_change):
            print(f"Skipped storing zero-power reading for {reading.get('appliance_id')}")
            # return a sentinel so callers can distinguish 'skipped' vs 'db error'
            return "skipped"

        # insert full reading document
        result = collection.insert_one(reading)
        print(f"Reading added successfully: {result.inserted_id}")
        return result.inserted_id

    except Exception as e:
        print(f"Error adding reading: {e}")
        return None


def _to_iso_doc(doc):
    """Convert a MongoDB document's datetime timestamp to ISO string for API consumers."""
    if not doc:
        return doc
    d = dict(doc)
    ts = d.get("timestamp")
    if isinstance(ts, datetime):
        d["timestamp"] = ts.isoformat()
    return d


def get_readings(limit=20000, hours_back=24):
    """Get readings from MongoDB with optional filtering.

    Returns list of readings with `timestamp` as ISO strings (for compatibility
    with existing code that calls datetime.fromisoformat on timestamps).
    """
    try:
        collection = get_collection()
        if collection is None:
            print("Failed to connect to MongoDB collection")
            return []

        since = datetime.now() - timedelta(hours=hours_back)
        cursor = collection.find(
            {"timestamp": {"$gte": since}},
            {"_id": 0}
        ).sort("timestamp", DESCENDING).limit(limit)

        readings = [_to_iso_doc(r) for r in cursor]
        print(f"Fetched {len(readings)} readings from MongoDB")
        return readings
    except Exception as e:
        print(f"Error fetching readings: {e}")
        return []


def get_readings_by_appliance(appliance_id, hours_back=24):
    """Get readings for a specific appliance (timestamps returned as ISO strings)."""
    try:
        collection = get_collection()
        if collection is None:
            return []

        since = datetime.now() - timedelta(hours=hours_back)
        cursor = collection.find(
            {"appliance_id": appliance_id, "timestamp": {"$gte": since}},
            {"_id": 0}
        ).sort("timestamp", DESCENDING)

        return [_to_iso_doc(r) for r in cursor]
    except Exception as e:
        print(f"Error fetching appliance readings: {e}")
        return []


def get_readings_since(since, appliance_id=None):
    """Return readings with timestamp >= since. `since` may be datetime or ISO string.

    If `appliance_id` is provided, filter to that appliance only.
    """
    try:
        collection = get_collection()
        if collection is None:
            return []
        since_dt = _ensure_dt(since)
        if since_dt is None:
            # If since is invalid, default to last 24 hours
            since_dt = datetime.now() - timedelta(days=1)

        query = {"timestamp": {"$gte": since_dt}}
        if appliance_id:
            query["appliance_id"] = appliance_id

        cursor = collection.find(query, {"_id": 0}).sort("timestamp", DESCENDING)
        return [_to_iso_doc(r) for r in cursor]
    except Exception as e:
        print(f"Error fetching readings since {since}: {e}")
        return []


def clear_old_readings(days_old=30):
    """Remove readings older than specified days."""
    try:
        collection = get_collection()
        if collection is None:
            return 0
        cutoff = datetime.now() - timedelta(days=days_old)
        result = collection.delete_many({"timestamp": {"$lt": cutoff}})
        print(f"Deleted {result.deleted_count} old readings")
        return result.deleted_count
    except Exception as e:
        print(f"Error clearing old readings: {e}")
        return 0


def get_database_stats():
    """Get database statistics."""
    try:
        collection = get_collection()
        if collection is None:
            return {"total_readings": 0, "latest_timestamp": None}

        total_readings = collection.count_documents({})
        latest_reading = collection.find_one(sort=[("timestamp", DESCENDING)])
        latest_ts = None
        if latest_reading and isinstance(latest_reading.get("timestamp"), datetime):
            latest_ts = latest_reading["timestamp"].isoformat()

        stats = {"total_readings": total_readings, "latest_timestamp": latest_ts}
        print(f"Database stats: {stats}")
        return stats
    except Exception as e:
        print(f"Error getting database stats: {e}")
        return {"total_readings": 0, "latest_timestamp": None}


def get_latest_status():
    """Return a dict of latest_status documents keyed by appliance_id with ISO timestamps."""
    try:
        collection = get_collection()
        if collection is None:
            return {}
        status_col = collection.database["latest_status"]
        cursor = status_col.find({}, {"_id": 0})
        result = {}
        for doc in cursor:
            d = dict(doc)
            ts = d.get("timestamp")
            if isinstance(ts, datetime):
                d["timestamp"] = ts.isoformat()
            result[d["appliance_id"]] = d
        return result
    except Exception as e:
        print(f"Error getting latest_status: {e}")
        return {}


def set_meter_initial(appliance_id, initial_kwh, timestamp=None):
    """Store the initial meter reading for the given appliance_id (kWh).

    The document is stored in the `meter` collection as:
    { appliance_id, initial_kwh, timestamp }
    """
    try:
        collection = get_collection()
        if collection is None:
            return False
        meter_col = collection.database["meter"]
        doc = {
            "appliance_id": appliance_id,
            "initial_kwh": float(initial_kwh),
            "timestamp": _ensure_dt(timestamp) or datetime.now()
        }
        meter_col.update_one({"appliance_id": appliance_id}, {"$set": doc}, upsert=True)
        return True
    except Exception as e:
        print(f"Error setting meter initial: {e}")
        return False


def get_meter_initials():
    """Return dict of appliance_id -> initial_kwh and timestamp (ISO)."""
    try:
        collection = get_collection()
        if collection is None:
            return {}
        meter_col = collection.database["meter"]
        cursor = meter_col.find({}, {"_id": 0})
        res = {}
        for d in cursor:
            td = dict(d)
            ts = td.get("timestamp")
            if isinstance(ts, datetime):
                td["timestamp"] = ts.isoformat()
            res[td["appliance_id"]] = td
        return res
    except Exception as e:
        print(f"Error fetching meter initials: {e}")
        return {}
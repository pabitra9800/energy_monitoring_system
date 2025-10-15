# utils.py

from collections import defaultdict
from datetime import datetime
from config import TIME_INTERVAL_HOURS

def calculate_energy(readings):
    """Calculate energy usage (kWh) per appliance using an event-based method.

    We assume `readings` is a list of dicts with keys: appliance_id, power_watts, timestamp
    (timestamp may be ISO string). We compute energy by summing (power_kW * duration_hours)
    between consecutive readings for the same appliance. If an appliance's last reading
    has no following reading in the window, we ignore the trailing open interval (or you
    can optionally use a fixed window end).
    """
    # Organize readings per appliance and sort by timestamp ascending
    per_appliance = defaultdict(list)
    for r in readings:
        aid = r.get('appliance_id')
        ts = r.get('timestamp')
        if isinstance(ts, str):
            try:
                ts = datetime.fromisoformat(ts)
            except Exception:
                continue
        if aid and isinstance(ts, datetime):
            per_appliance[aid].append((ts, r.get('power_watts', 0)))

    usage = defaultdict(float)
    for aid, entries in per_appliance.items():
        entries.sort(key=lambda x: x[0])
        # compute energy between consecutive points
        for i in range(len(entries) - 1):
            t0, p0 = entries[i]
            t1, _ = entries[i + 1]
            duration_hours = (t1 - t0).total_seconds() / 3600.0
            energy_kwh = (p0 / 1000.0) * duration_hours
            usage[aid] += energy_kwh

    return dict(usage)


# def latest_by_appliance(readings):
    """Get latest reading per appliance"""
    latest = {}
    for r in reversed(readings):
        if r['appliance_id'] not in latest:
            latest[r['appliance_id']] = r
    return latest

def latest_by_appliance(readings):
    """
    Return a dict of latest reading per appliance_id.
    Keys: appliance_id, Values: full reading dict (most recent by timestamp).
    """
    latest = {}
    # helper to parse timestamp (handle datetime or ISO string)
    def _ts(r):
        ts = r.get("timestamp")
        if isinstance(ts, datetime):
            return ts
        try:
            return datetime.fromisoformat(ts)
        except Exception:
            return datetime.min

    # sort readings newest first and pick first occurrence per appliance
    for r in sorted(readings, key=_ts, reverse=True):
        aid = r.get("appliance_id")
        if aid and aid not in latest:
            latest[aid] = r
    return latest

def is_in_time_range(hour, start, end):
    """Check if hour is in start-end range (supports wrapping around midnight)"""
    if start <= end:  # normal range
        return start <= hour <= end
    else:  # wraps around midnight
        return hour >= start or hour <= end


def group_by_hour(readings):
    """Aggregate energy into hourly buckets using event durations.

    This uses the same event-based approach as calculate_energy but attributes
    each interval's energy to the hour in which the interval start falls.
    """
    # Build per-appliance sorted entries
    per_appliance = defaultdict(list)
    for r in readings:
        ts = r.get('timestamp')
        if isinstance(ts, str):
            try:
                ts = datetime.fromisoformat(ts)
            except Exception:
                continue
        if not isinstance(ts, datetime):
            continue
        per_appliance[r['appliance_id']].append((ts, r.get('power_watts', 0)))

    usage_by_hour = defaultdict(float)
    for entries in per_appliance.values():
        entries.sort(key=lambda x: x[0])
        for i in range(len(entries) - 1):
            t0, p0 = entries[i]
            t1, _ = entries[i + 1]
            duration_hours = (t1 - t0).total_seconds() / 3600.0
            energy_kwh = (p0 / 1000.0) * duration_hours
            usage_by_hour[t0.hour] += energy_kwh

    return dict(usage_by_hour)

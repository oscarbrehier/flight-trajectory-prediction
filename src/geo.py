import numpy as np

EARTH_RADIUS_KM = 6371.0
KM_PER_DEG_LAT = 110.57
KM_PER_DEG_LON_EQUATOR = 111.32

CDG_COORDS = {
	"lat": 49.01,
	"lon": 2.55
}

def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance between two points on Earth in km."""
    
    lat1_rad = np.radians(lat1)
    lon1_rad = np.radians(lon1)
    lat2_rad = np.radians(lat2)
    lon2_rad = np.radians(lon2)

    dlat = lat2_rad - lat1_rad
    dlon = lon2_rad - lon1_rad

    a = (
        np.square(np.sin(dlat / 2))
        + np.cos(lat1_rad) * np.cos(lat2_rad) * np.square(np.sin(dlon / 2))
	)
    distance = 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(a))
    return distance

def _km_per_deg_lon(origin_lat):
    """Length of one degree of longitude, in km, at a given altitude.
    
    Degrees of longitude get shorter towards the poles, by a factor of
    cos(latitude): about 111.32km at the equator, about 73km at Paris."""
    return KM_PER_DEG_LON_EQUATOR * np.cos(np.radians(origin_lat))

def to_local_xy(lat, lon, origin):
    """Convert the latitude/longitude to x/y in km relative to an origin point.
    
    x = km east of the origin, y = km north of the origin. Uses a flat
    (equirectangular) approximation, accurate to well under 1% over a
    region the size of the Paris bounding box.
    
    Args:
        lat, lon: Latitude and longitude in degrees (numbers or columns).
        origin: Dict with "lat" and "lon" of the origin, e.g. CDG_COORDS.
        
    Returns (x_km, y_km), same shape as the inputs.
    """
    km_per_deg_lon = _km_per_deg_lon(origin["lat"])
    x_km = (lon - origin["lon"]) * km_per_deg_lon
    y_km = (lat - origin["lat"]) * KM_PER_DEG_LAT
    return (x_km, y_km)

def to_latlon(x_km, y_km, origin):
    """Convert x/y in km relative to an origin point back to latitude/longitude.

    The reverse of to_local_xy, using the same flat approximation, so
    to_latlon(*to_local_xy(lat, lon, origin), origin) gives back (lat, lon).

    Args:
        x_km: Distance east of the origin, in km (number or column).
        y_km: Distance north of the origin, in km (number or column).
        origin: Dict with "lat" and "lon" of the origin, e.g. CDG_COORDS.
    
    Returns (latitude, longitude), same shape as the inputs.
    """
    km_per_deg_lon = _km_per_deg_lon(origin["lat"])
    lat = origin["lat"] + y_km / KM_PER_DEG_LAT
    lon = origin["lon"] + x_km / km_per_deg_lon
    return (lat, lon)
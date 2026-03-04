import math

def calculate_distance(lat1, lon1, lat2, lon2):
    """
    Calculate the great circle distance between two points 
    on the earth (specified in decimal degrees) using Haversine formula.
    Returns distance in meters.
    """
    # Convert decimal degrees to radians 
    lon1, lat1, lon2, lat2 = map(math.radians, [lon1, lat1, lon2, lat2])

    # Haversine formula 
    dlon = lon2 - lon1 
    dlat = lat2 - lat1 
    a = math.sin(dlat/2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon/2)**2
    c = 2 * math.asin(math.sqrt(a)) 
    r = 6371000 # Radius of earth in meters.
    return c * r

def is_point_in_polygon(lat, lng, polygon_points):
    """
    Ray-Casting algorithm to determine if a point (lat, lng) is inside a 2D polygon.
    polygon_points is a list of dictionaries: [{'lat': float, 'lng': float}, ...]
    """
    if not polygon_points or len(polygon_points) < 3:
        return False
        
    inside = False
    n = len(polygon_points)
    
    p1 = polygon_points[0]
    for i in range(1, n + 1):
        p2 = polygon_points[i % n]
        
        # Check intersection
        if lng > min(p1['lng'], p2['lng']):
            if lng <= max(p1['lng'], p2['lng']):
                if lat <= max(p1['lat'], p2['lat']):
                    if p1['lng'] != p2['lng']:
                        xints = (lng - p1['lng']) * (p2['lat'] - p1['lat']) / (p2['lng'] - p1['lng']) + p1['lat']
                    if p1['lat'] == p2['lat'] or lat <= xints:
                        inside = not inside
        p1 = p2
        
    return inside

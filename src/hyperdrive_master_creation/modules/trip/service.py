

from sqlalchemy import text
from app_config.secrets import secrets



class TripDetails():
    
    def __init__(self, session, user_id, allowed_locations):
        self.session = session
        self.user_id = user_id
        self.allowed_locations = allowed_locations
    
    def _get_trip(self, trip_id):
        q = text(f"""
            SELECT trip_id, vehicle_id, breakdown_vehicle_id, 
                t.is_active, trip_status, pm.device_id, t.padlock_id, 
                ARRAY_AGG(ssm.loc ORDER BY ssm.sequence_order) as routes
            FROM {secrets.SCHEMA}.trip t
            INNER JOIN {secrets.SCHEMA}.store_sequence_mast ssm on ssm.route_id = t.route_id
            LEFT JOIN {secrets.SCHEMA}.padlock_mast pm on pm.id = t.padlock_id
            WHERE trip_id = :t
            GROUP BY 1,2,3,4,5,6,7
        """)
        print("🐍 File: breakdown/service.py | Line: 28 | _get_trip ~ q",q)
        return self.session.execute(q, {"t": trip_id}).mappings().fetchone()

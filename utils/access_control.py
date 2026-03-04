from flask_login import current_user

def is_access_allowed(role):
    from models import SystemSettings
    try:
        settings = SystemSettings.query.first()
        if settings and settings.emergency_mode:
            return False, f"CRITICAL LOCKDOWN: {settings.emergency_message}"
    except Exception as e:
        print(f"Error checking emergency state: {e}")
        pass
    
    return True, "Access Allowed"

def get_active_class(department):
    from models import ClassSchedule
    from datetime import datetime, timedelta
    
    # If the timetable is completely empty, fail-open (allow all) so the system isn't bricked before setup
    if ClassSchedule.query.count() == 0:
        return True, "Unlocked", None
        
    now = datetime.now()
    current_day = now.weekday()
    current_time_str = now.strftime("%H:%M")
    
    schedules = ClassSchedule.query.filter_by(department=department, day_of_week=current_day).all()
    
    for s in schedules:
        # 15 minute buffer before class starts
        st = datetime.strptime(s.start_time, "%H:%M")
        buffer_st = st.replace(year=now.year, month=now.month, day=now.day) - timedelta(minutes=15)
        st_str = buffer_st.strftime("%H:%M")
        
        if st_str <= current_time_str <= s.end_time:
            return True, "Active Class", s
            
    return False, f"Access Denied: No active class currently scheduled for {department}.", None

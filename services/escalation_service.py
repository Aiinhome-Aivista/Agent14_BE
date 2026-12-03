from datetime import datetime, UTC, timedelta
from database.db_connection import query
from utils.logger import get_logger
from services.email_service import send_escalation_email

log = get_logger("escalation_service")

def get_escalation_interval():
    result = query("SELECT config_value FROM system_configs WHERE config_key = 'escalation_interval_minutes'")
    if result and len(result) > 0:
        try:
            return int(result[0]['config_value'])
        except ValueError:
            pass
    return 1 # default to 1 minute

def process_escalations():
    log.info("Starting process_escalations job...")
    interval_minutes = get_escalation_interval()
    now = datetime.now()
    
    # Fetch engineers ordered by ID
    engineers = query("SELECT id, email, full_name FROM users WHERE role_id = 2 ORDER BY id ASC")
    if not engineers:
        log.warning("No engineers found in the system. Skipping escalations.")
        return

    # Fetch tickets that need attention
    tickets = query("SELECT id, ticket_ref, issue, raising_time FROM tickets WHERE status IN ('open', 'escalated')")
    
    for ticket in tickets:
        ticket_id = ticket['id']
        ticket_ref = ticket['ticket_ref']
        issue = ticket['issue']
        raising_time = ticket['raising_time']
        
        # Get latest escalation
        escalations = query(
            "SELECT escalation_level, email_sent_at, engineer_user_id FROM ticket_escalations WHERE ticket_id = %s ORDER BY escalation_level DESC LIMIT 1",
            (ticket_id,)
        )
        
        current_level = 0
        last_action_time = raising_time
        previous_engineer_name = None
        
        if escalations and len(escalations) > 0:
            latest = escalations[0]
            current_level = latest['escalation_level']
            last_action_time = latest['email_sent_at']
            
            # Find name of previous engineer
            prev_eng_id = latest['engineer_user_id']
            for eng in engineers:
                if eng['id'] == prev_eng_id:
                    previous_engineer_name = eng['full_name']
                    break
        
        # Calculate time difference
        if not last_action_time:
            last_action_time = raising_time
            
        time_diff = now - last_action_time
        
        if time_diff >= timedelta(minutes=interval_minutes):
            next_level = current_level + 1
            engineer_index = next_level - 1
            
            # If we've run out of engineers, we stop escalating
            if engineer_index >= len(engineers):
                log.info(f"Ticket {ticket_ref} has reached maximum escalation level. No more engineers to notify.")
                continue
                
            next_engineer = engineers[engineer_index]
            
            # Send email
            sent = send_escalation_email(
                to_email=next_engineer['email'],
                engineer_name=next_engineer['full_name'],
                ticket_ref=ticket_ref,
                issue=issue,
                escalation_level=next_level,
                previous_engineer_name=previous_engineer_name
            )
            
            if sent:
                # Update ticket status if it's the first escalation
                if current_level == 0:
                    query("UPDATE tickets SET status = 'escalated', assigned_to = %s WHERE id = %s", (next_engineer['full_name'], ticket_id,), commit=True)
                else:
                    query("UPDATE tickets SET assigned_to = %s WHERE id = %s", (next_engineer['full_name'], ticket_id,), commit=True)
                
                # Log escalation
                query(
                    "INSERT INTO ticket_escalations (ticket_id, engineer_user_id, escalation_level, email_sent_at) VALUES (%s, %s, %s, %s)",
                    (ticket_id, next_engineer['id'], next_level, now),
                    commit=True
                )
                log.info(f"Successfully escalated ticket {ticket_ref} to level {next_level}.")

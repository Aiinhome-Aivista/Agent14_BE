import sys
import os

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from services.escalation_service import process_escalations
import traceback

if __name__ == "__main__":
    print("Testing process_escalations...")
    try:
        process_escalations()
        print("Done process_escalations.")
    except Exception as e:
        print("Exception occurred!")
        traceback.print_exc()

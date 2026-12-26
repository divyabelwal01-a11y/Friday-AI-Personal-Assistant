
"""Create demo users and realistic demo data.
   python seed.py            -> add demo data (skips if the demo user exists)
   python seed.py --reset    -> wipe the database first"""
import argparse
import json
import sys
from datetime import datetime, timedelta

from jarvis import create_app
from jarvis.extensions import db
from jarvis.models import (AuthorizedCommand, CalendarEvent, Conversation, Document, Memory, Message, Note, Reminder,
                           Task, User, UserSettings)
from jarvis.nlp.engine import get_classifier

SAMPLE_DOC = """Quarterly Project Report - Atlas Platform. The Atlas platform team shipped the new billing service in October and reduced invoice errors by 38 percent. Customer support tickets about billing fell from 420 to 260 per month. The mobile app redesign is on schedule, and the beta release is planned for 15 December. The main risk is the dependency on the payments vendor, whose sandbox has been unstable. The team recommends adding a second payment provider before the holiday season. Infrastructure costs rose by 6 percent because of additional logging, which will be reduced by sampling debug logs. Hiring continues for two backend engineers and one designer. The budget for the next quarter is approved at 1.2 million rupees, with 40 percent reserved for cloud infrastructure. Next steps are to finalize the security review, complete load testing, and publish the migration guide for enterprise customers."""


def seed(reset=False):
    app = create_app()
    with app.app_context():
        if reset:
            db.drop_all()
            db.create_all()
            from jarvis.models import ensure_default_settings
            ensure_default_settings()
        if User.query.filter_by(username="demo").first():
            print("Demo data already present. Use --reset to rebuild.")
            return
        now = datetime.now()
        admin = User(username="admin", email="admin@jarvis.local", role="admin", can_automate=True)
        admin.set_password("Admin@12345")
        admin.settings = UserSettings(city="Mumbai")
        demo = User(username="demo", email="demo@jarvis.local", role="user", can_automate=True)
        demo.set_password("Demo@12345")
        demo.settings = UserSettings(city="Delhi", auto_speak=False)
        db.session.add_all([admin, demo])
        db.session.flush()
        u = demo.id

        db.session.add_all([
            Memory(user_id=u, key="name", value="Alex"),
            Memory(user_id=u, key="favorite color", value="cyan"),
            Memory(user_id=u, key="favorite food", value="masala dosa"),
            Task(user_id=u, title="Prepare slides for Monday's review", priority="high", due_date=now + timedelta(days=1, hours=2)),
            Task(user_id=u, title="Renew library membership", priority="low", due_date=now + timedelta(days=5)),
            Task(user_id=u, title="Reply to the vendor email", priority="medium", due_date=now + timedelta(hours=5)),
            Task(user_id=u, title="Book dentist appointment", priority="medium"),
            Task(user_id=u, title="Submit expense report", priority="medium", status="done", completed_at=now - timedelta(days=1)),
            Note(user_id=u, title="Weekend trip ideas", content="Lonavala for the monsoon views, pack rain jackets. Check the train timings on Friday.", pinned=True),
            Note(user_id=u, title="Book list", content="Deep Work, Atomic Habits, The Pragmatic Programmer."),
            Note(user_id=u, title="Wi-Fi", content="Guest network password is on the fridge note."),
            CalendarEvent(user_id=u, title="Team stand-up", start=(now + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0), end=(now + timedelta(days=1)).replace(hour=10, minute=30, second=0, microsecond=0), location="Meeting room 2"),
            CalendarEvent(user_id=u, title="Lunch with Priya", start=(now + timedelta(days=2)).replace(hour=13, minute=0, second=0, microsecond=0), location="Cafe Mocha"),
            CalendarEvent(user_id=u, title="Project review", start=(now + timedelta(days=4)).replace(hour=15, minute=30, second=0, microsecond=0)),
            Reminder(user_id=u, title="Drink water", remind_at=now + timedelta(hours=1)),
            Reminder(user_id=u, title="Wake up", remind_at=(now + timedelta(days=1)).replace(hour=6, minute=30, second=0, microsecond=0), kind="alarm"),
            Document(user_id=u, filename="atlas_quarterly_report.txt", stored_name="demo-atlas.txt", text=SAMPLE_DOC, char_count=len(SAMPLE_DOC)),
        ])

        conv = Conversation(user_id=u, title="Getting started")
        db.session.add(conv)
        db.session.flush()
        script = [("user", "Hello", None, None), ("assistant", "Good evening, Alex. How can I help you today? You have 4 open tasks.", "greeting", "ml"),
                  ("user", "What is 15 percent of 240?", None, None), ("assistant", "((15/100)*240) = **36**", "calculate", "rule"),
                  ("user", "Remind me to drink water in 1 hour", None, None), ("assistant", "Done. I've set a reminder \"drink water\".", "reminder", "rule")]
        for role, text, intent, src in script:
            db.session.add(Message(conversation_id=conv.id, user_id=u, role=role, content=text, intent=intent, source=src,
                                   confidence=0.97 if role == "assistant" else None, meta=json.dumps({})))

        if sys.platform.startswith("win"):
            cmds = [("system info", "Basic computer information", ["systeminfo"]), ("network status", "Show IP configuration", ["ipconfig"]),
                    ("disk usage", "Show disk free space", ["cmd", "/c", "wmic logicaldisk get caption,freespace,size"])]
        else:
            cmds = [("system info", "Kernel and OS information", ["uname", "-a"]), ("network status", "Show IP addresses", ["hostname", "-I"]),
                    ("disk usage", "Show disk free space", ["df", "-h"])]
        for name, desc, argv in cmds:
            db.session.add(AuthorizedCommand(name=name, description=desc, argv=json.dumps(argv)))
        db.session.commit()
        print("Training the intent model ...")
        get_classifier().retrain()
        print("Done.\n  admin / Admin@12345   (administrator)\n  demo  / Demo@12345    (regular user with automation)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    seed(ap.parse_args().reset)

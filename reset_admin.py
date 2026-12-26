from jarvis import create_app
from jarvis.extensions import db
from jarvis.models import User

app = create_app()

with app.app_context():

    admin = User.query.filter_by(username="admin").first()

    if admin is None:
        admin = User(
            username="admin",
            email="admin@jarvis.local",
            role="admin",
            can_automate=True
        )
        db.session.add(admin)

    admin.role = "admin"
    admin.is_active_user = True
    admin.set_password("FridayAdmin#2026")

    db.session.commit()

    print("Admin account successfully configured!")
    print("Username: admin")
    print("Password: FridayAdmin#2026")
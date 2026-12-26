from jarvis import create_app
from jarvis.models import User

app = create_app()

with app.app_context():

    print("\n--- DATABASE CHECK ---")
    print("Database:", app.config["SQLALCHEMY_DATABASE_URI"])

    print("\n--- REGISTERED USERS ---")

    users = User.query.all()

    for user in users:
        print(
            "Username:", user.username,
            "| Role:", user.role,
            "| Active:", user.is_active_user
        )

    admin = User.query.filter_by(username="admin").first()

    print("\n--- ADMIN CHECK ---")

    if admin:
        print("Admin account exists!")
        print("Admin role:", admin.role)
        print("Active:", admin.is_active_user)
        print(
            "FridayAdmin#2026 works:",
            admin.check_password("FridayAdmin#2026")
        )
        print(
            "Admin@12345 works:",
            admin.check_password("Admin@12345")
        )
    else:
        print("Admin account DOES NOT exist!")
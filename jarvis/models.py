
"""SQLAlchemy models. Reminder/event times are naive local times of the machine running Jarvis."""
import json
import secrets
from datetime import datetime, timedelta, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db, login_manager


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(dt):
    return dt.isoformat(timespec="minutes") if dt else None


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(32), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(10), default="user", nullable=False)  # admin | user
    is_active_user = db.Column(db.Boolean, default=True, nullable=False)
    can_automate = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    last_login = db.Column(db.DateTime)
    settings = db.relationship("UserSettings", backref="user", uselist=False, cascade="all, delete-orphan")

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def is_active(self):  # Flask-Login hook
        return self.is_active_user

    def get_settings(self):
        if not self.settings:
            self.settings = UserSettings()
            db.session.flush()
        return self.settings

    def to_dict(self):
        return dict(id=self.id, username=self.username, email=self.email, role=self.role,
                    can_automate=self.can_automate, is_active=self.is_active_user,
                    created_at=iso(self.created_at), last_login=iso(self.last_login))


@login_manager.user_loader
def load_user(uid):
    return db.session.get(User, int(uid))


class UserSettings(db.Model):
    __tablename__ = "user_settings"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    theme = db.Column(db.String(10), default="dark")
    voice_engine = db.Column(db.String(10), default="openai")  # openai | browser | python
    voice_name = db.Column(db.String(200), default="")
    voice_rate = db.Column(db.Float, default=1.0)
    voice_pitch = db.Column(db.Float, default=1.0)
    voice_volume = db.Column(db.Float, default=1.0)
    language = db.Column(db.String(10), default="en-US")
    city = db.Column(db.String(80), default="Mumbai")
    auto_speak = db.Column(db.Boolean, default=True)
    continuous = db.Column(db.Boolean, default=False)
    wake_word = db.Column(db.String(20), default="friday")
    FIELDS = ("theme", "voice_engine", "voice_name", "voice_rate", "voice_pitch", "voice_volume",
              "language", "city", "auto_speak", "continuous", "wake_word")

    def to_dict(self):
        return {f: getattr(self, f) for f in self.FIELDS}


DEFAULT_SETTINGS = {
    "bot_name": "Friday",
    "greeting": "How can I help you today?",
    "confidence_threshold": "0.35",
    "ai_enabled": "true",
    "context_turns": "6",
    "registration_open": "false",
    "automation_enabled": "true",
    "news_feed": "http://feeds.bbci.co.uk/news/rss.xml",
    "default_city": "Mumbai",
}


class AppSetting(db.Model):
    __tablename__ = "app_settings"
    key = db.Column(db.String(60), primary_key=True)
    value = db.Column(db.String(500), nullable=False)


def get_setting(key, default=None):
    row = db.session.get(AppSetting, key)
    if row:
        return row.value
    return DEFAULT_SETTINGS.get(key, default)


def set_setting(key, value):
    row = db.session.get(AppSetting, key)
    if row:
        row.value = str(value)
    else:
        db.session.add(AppSetting(key=key, value=str(value)))


def ensure_default_settings():
    for k, v in DEFAULT_SETTINGS.items():
        if not db.session.get(AppSetting, k):
            db.session.add(AppSetting(key=k, value=v))
    db.session.commit()


class Conversation(db.Model):
    __tablename__ = "conversations"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True, nullable=False)
    title = db.Column(db.String(120), default="New conversation")
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    messages = db.relationship("Message", backref="conversation", cascade="all, delete-orphan",
                               order_by="Message.id")

    def to_dict(self):
        return dict(id=self.id, title=self.title, created_at=iso(self.created_at),
                    updated_at=iso(self.updated_at), count=len(self.messages))


class Message(db.Model):
    __tablename__ = "messages"
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey("conversations.id"), index=True, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True, nullable=False)
    role = db.Column(db.String(10), nullable=False)  # user | assistant
    content = db.Column(db.Text, nullable=False)
    intent = db.Column(db.String(40))
    confidence = db.Column(db.Float)
    source = db.Column(db.String(20))
    meta = db.Column(db.Text, default="{}")
    created_at = db.Column(db.DateTime, default=utcnow, index=True)

    def meta_dict(self):
        try:
            return json.loads(self.meta or "{}")
        except ValueError:
            return {}

    def to_dict(self):
        m = self.meta_dict()
        return dict(id=self.id, role=self.role, content=self.content, intent=self.intent,
                    confidence=self.confidence, source=self.source, card=m.get("card"),
                    created_at=iso(self.created_at))


class Task(db.Model):
    __tablename__ = "tasks"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")
    priority = db.Column(db.String(10), default="medium")
    status = db.Column(db.String(10), default="open")
    due_date = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=utcnow)
    completed_at = db.Column(db.DateTime)

    def to_dict(self):
        return dict(id=self.id, title=self.title, description=self.description, priority=self.priority,
                    status=self.status, due_date=iso(self.due_date), created_at=iso(self.created_at))


class Note(db.Model):
    __tablename__ = "notes"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True, nullable=False)
    title = db.Column(db.String(120), default="")
    content = db.Column(db.Text, nullable=False)
    pinned = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    def to_dict(self):
        return dict(id=self.id, title=self.title, content=self.content, pinned=self.pinned,
                    updated_at=iso(self.updated_at))


class Reminder(db.Model):
    __tablename__ = "reminders"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    remind_at = db.Column(db.DateTime, nullable=False, index=True)
    kind = db.Column(db.String(10), default="reminder")  # reminder | alarm
    status = db.Column(db.String(10), default="pending")  # pending | fired | dismissed
    created_at = db.Column(db.DateTime, default=utcnow)

    def to_dict(self):
        return dict(id=self.id, title=self.title, remind_at=iso(self.remind_at), kind=self.kind,
                    status=self.status)


class CalendarEvent(db.Model):
    __tablename__ = "calendar_events"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")
    location = db.Column(db.String(200), default="")
    start = db.Column(db.DateTime, nullable=False, index=True)
    end = db.Column(db.DateTime)

    def to_dict(self):
        return dict(id=self.id, title=self.title, description=self.description, location=self.location,
                    start=iso(self.start), end=iso(self.end))


class Document(db.Model):
    __tablename__ = "documents"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True, nullable=False)
    filename = db.Column(db.String(200), nullable=False)
    stored_name = db.Column(db.String(80), nullable=False)
    text = db.Column(db.Text, default="")
    char_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=utcnow)

    def to_dict(self):
        return dict(id=self.id, filename=self.filename, chars=self.char_count, created_at=iso(self.created_at))


class Memory(db.Model):
    """Facts Jarvis remembers about the user (name, favourites, ...)."""
    __tablename__ = "memories"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True, nullable=False)
    key = db.Column(db.String(60), nullable=False)
    value = db.Column(db.String(300), nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    __table_args__ = (db.UniqueConstraint("user_id", "key", name="uq_memory_user_key"),)

    def to_dict(self):
        return dict(id=self.id, key=self.key, value=self.value)


class PendingAction(db.Model):
    """A sensitive action waiting for explicit user confirmation."""
    __tablename__ = "pending_actions"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True, nullable=False)
    token = db.Column(db.String(40), unique=True, nullable=False, default=lambda: secrets.token_urlsafe(18))
    action = db.Column(db.String(30), nullable=False)
    payload = db.Column(db.Text, default="{}")
    label = db.Column(db.String(200), default="")
    status = db.Column(db.String(12), default="pending")  # pending | done | cancelled | expired
    expires_at = db.Column(db.DateTime, default=lambda: utcnow() + timedelta(minutes=2))

    def payload_dict(self):
        return json.loads(self.payload or "{}")


class AuthorizedCommand(db.Model):
    """Admin-approved named commands. argv is a fixed list; it is never built from user input."""
    __tablename__ = "authorized_commands"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), unique=True, nullable=False)
    description = db.Column(db.String(200), default="")
    argv = db.Column(db.Text, nullable=False)  # JSON list of strings
    enabled = db.Column(db.Boolean, default=True)

    def argv_list(self):
        return [str(x) for x in json.loads(self.argv)]


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, index=True)
    action = db.Column(db.String(40), nullable=False)
    detail = db.Column(db.String(300), default="")
    ok = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=utcnow, index=True)

    @staticmethod
    def add(user_id, action, detail="", ok=True):
        db.session.add(AuditLog(user_id=user_id, action=action, detail=str(detail)[:300], ok=ok))
        db.session.commit()

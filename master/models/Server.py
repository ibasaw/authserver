from mongoengine import Document, StringField, DateTimeField, IntField, ReferenceField
import datetime

from enum import Enum
from models.User import User

class ServerStatus(Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    MAINTENANCE = "maintenance"
    FULL = "full"

class Server(Document):
    name = StringField(required=True, default="")
    ip = StringField(required=True, default="")
    port = IntField(required=True, default=2302)
    map = StringField(required=True, default="")
    players = IntField(required=True, default=0)
    max_players = IntField(required=True, default=100)
    version = StringField(required=True, default="1.0.0")
    password = StringField(required=True, default="")
    region = StringField(required=True, default="")
    rcon_password = StringField(required=True, default="")
    created_at = DateTimeField(default=lambda: datetime.datetime.now(datetime.timezone.utc))
    updated_at = DateTimeField(default=lambda: datetime.datetime.now(datetime.timezone.utc))
    status = StringField(required=True, default=ServerStatus.OFFLINE)
    tick_rate = IntField(required=True, default=100)
    last_heartbeat = DateTimeField(default=lambda: datetime.datetime.now(datetime.timezone.utc))

    creator = ReferenceField(User, required=True)

    meta = {
        'collection': 'servers',
        'indexes': ['ip', 'port']
    }
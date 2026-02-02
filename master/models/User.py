from mongoengine import Document, StringField, EmailField, DateTimeField
import datetime
from typing import ClassVar

class User(Document):
    """
    User model for MongoDB.
    
    The 'id' field is automatically added by MongoEngine as the primary key (_id).
    """

    username = StringField(required=True, unique=True, max_length=50)
    """The user's unique username/displayname."""

    email = EmailField(required=True, unique=True)
    """The user's unique email address."""

    selected_skin = StringField(default="mullins_non_combat")
    """The user's selected skin identifier."""

    # Hashed password (e.g., using bcrypt)
    password_hash = StringField(required=True)
    """The user's hashed password."""

    created_at = DateTimeField(default=lambda: datetime.datetime.now(datetime.timezone.utc))
    """Timestamp of when the user was created."""

    updated_at = DateTimeField(default=lambda: datetime.datetime.now(datetime.timezone.utc))
    """Timestamp of when the user was last updated."""
    
    last_login = DateTimeField()
    """Wann der Benutzer sich zuletzt eingeloggt hat."""

    meta: ClassVar[dict[str, object]] = {
        'collection': 'users',  # Name of the collection in MongoDB
        'indexes': ['username', 'email']
    }
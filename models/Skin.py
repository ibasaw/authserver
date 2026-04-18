from mongoengine import Document, StringField, DateTimeField
from typing import ClassVar

class Skin(Document):
    skin_name = StringField(required=True, unique=True)  # z.B. "recon_red"
    owner_user_id = StringField(required=False)        # None = offizieller System Skin
    file_path = StringField(required=True)             # für Assetbundle etc.
    upload_date = DateTimeField()
    status = StringField(choices=["approved", "pending", "rejected","system"], default="pending")
    meta: ClassVar[dict[str, object]] = {
        'collection': 'skins',
        'indexes': ['skin_id', 'owner_user_id', 'status']
    }

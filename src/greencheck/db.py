import os
from dotenv import load_dotenv
from pymongo import MongoClient
from pymongo.errors import ServerSelectionTimeoutError

load_dotenv()


def get_db():
    uri = os.getenv("MONGO_URI", "mongodb://localhost:27017")
    db_name = os.getenv("MONGO_DB", "greencheck")

    client = MongoClient(uri, serverSelectionTimeoutMS=3000)
    # Using try and except to check if the MongoDB server is running
    try:
        client.admin.command("ping")
    except ServerSelectionTimeoutError:
        raise RuntimeError("MongoDB not running")   
    return client[db_name]


if __name__ == "__main__":
    db = get_db()
    print("Connected to:", db.name)
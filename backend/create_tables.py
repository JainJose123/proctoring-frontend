import datetime
from sqlalchemy import create_engine, Column, Integer, String, DateTime
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.declarative import declarative_base

print("--- SCRIPT STARTED ---")

# Ensure this matches your main.py DATABASE_URL
DATABASE_URL = "postgresql://postgres:123@127.0.0.1/postgres"

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# --- Copied Models from main.py ---
class ProctoringEvent(Base):
    __tablename__ = "proctoring_events"
    id = Column(Integer, primary_key=True, index=True)
    event_type = Column(String, index=True)
    timestamp = Column(DateTime, default=datetime.datetime.utcnow)

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True)
    hashed_password = Column(String)

try:
    print("Attempting to connect to the database and create tables...")
    # This command creates the 'users' and 'proctoring_events' tables
    Base.metadata.create_all(bind=engine)
    print("✅ SUCCESS: Tables should now be created in your database.")
except Exception as e:
    print("❌ FAILED: An error occurred while connecting or creating tables.")
    print(e)

print("--- SCRIPT FINISHED ---")
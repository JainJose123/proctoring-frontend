import base64
import cv2
import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from ultralytics import YOLO
import mediapipe as mp
from sqlalchemy import create_engine, Column, Integer, String, DateTime
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.ext.declarative import declarative_base
import datetime
from datetime import timedelta
from pydantic import BaseModel
from jose import JWTError, jwt
from passlib.context import CryptContext

# --- Database Setup ---
DATABASE_URL = "postgresql://postgres:123@127.0.0.1/postgres"
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# --- Database Models ---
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

# The Base.metadata.create_all() line has been removed from here.

# --- Security Setup ---
SECRET_KEY = "your-super-secret-key-that-is-long-and-random"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# --- Pydantic Models ---
class Token(BaseModel):
    access_token: str
    token_type: str

class UserCreate(BaseModel):
    username: str
    password: str

# --- Security Helper Functions ---
def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: timedelta | None = None):
    to_encode = data.copy()
    expire_time = datetime.datetime.utcnow() + (expires_delta or timedelta(minutes=15))
    to_encode.update({"exp": expire_time})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# --- FastAPI App Setup ---
app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

# --- AI Model Loading ---
model = YOLO("yolov8n.pt")
mp_face_mesh = mp.solutions.face_mesh
face_mesh = mp_face_mesh.FaceMesh(max_num_faces=1, refine_landmarks=True, min_detection_confidence=0.5, min_tracking_confidence=0.5)

# --- Helper function for DB events ---
def create_proctoring_event(db: Session, event_type: str, username: str):
    print(f"Logged event to DB: {username} - {event_type}")
    db_event = ProctoringEvent(event_type=f"{username}: {event_type}")
    db.add(db_event)
    db.commit()
    db.refresh(db_event)
    return db_event

# --- API Endpoints ---
@app.post("/register")
def register_user(user: UserCreate, db: Session = Depends(get_db)):
    # ... (endpoint code remains the same)
    db_user = db.query(User).filter(User.username == user.username).first()
    if db_user:
        raise HTTPException(status_code=400, detail="Username already registered")
    hashed_password = get_password_hash(user.password)
    new_user = User(username=user.username, hashed_password=hashed_password)
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return {"username": new_user.username, "message": "User created successfully"}

@app.post("/token", response_model=Token)
async def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    # ... (endpoint code remains the same)
    user = db.query(User).filter(User.username == form_data.username).first()
    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password", headers={"WWW-Authenticate": "Bearer"})
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(data={"sub": user.username}, expires_delta=access_token_expires)
    return {"access_token": access_token, "token_type": "bearer"}

@app.websocket("/ws/analysis")
async def websocket_endpoint(websocket: WebSocket, token: str):
    # ... (your full WebSocket logic remains the same) ...
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if not username:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return
    except JWTError:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()
    print(f"Client '{username}' connected")
    db = SessionLocal()
    target_person_id = None
    try:
        while True:
            payload = await websocket.receive_json()
            message_type = payload.get("type")

            if message_type == "video_frame":
                image_data = payload.get("image")
                if not image_data: continue

                header, encoded = image_data.split(",", 1)
                image_bytes = base64.b64decode(encoded)
                np_arr = np.frombuffer(image_bytes, np.uint8)
                frame = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)

                results = model.track(frame, persist=True, verbose=False)

                persons = []
                events = {"is_talking": False, "is_looking_away": False}

                if results[0].boxes.id is not None:
                    track_ids = results[0].boxes.id.int().cpu().tolist()
                    boxes = results[0].boxes.xyxy.tolist()
                    
                    if target_person_id is None and track_ids:
                        target_person_id = track_ids[0]
                    
                    for box, track_id in zip(boxes, track_ids):
                        is_target = (track_id == target_person_id)
                        persons.append({"bbox": box, "is_target": is_target})

                        if is_target:
                            x1, y1, x2, y2 = map(int, box)
                            target_crop = frame[y1:y2, x1:x2]
                            if target_crop.size > 0:
                                rgb_crop = cv2.cvtColor(target_crop, cv2.COLOR_BGR2RGB)
                                mesh_results = face_mesh.process(rgb_crop)
                                if mesh_results.multi_face_landmarks:
                                    face_landmarks = mesh_results.multi_face_landmarks[0]
                                    
                                    lip_distance = abs(face_landmarks.landmark[13].y - face_landmarks.landmark[14].y)
                                    if lip_distance > 0.02:
                                        events["is_talking"] = True
                                        create_proctoring_event(db, "LIP_MOVEMENT", username)
                                    
                                    left_iris = face_landmarks.landmark[473]
                                    left_eye_outer, left_eye_inner = face_landmarks.landmark[33], face_landmarks.landmark[133]
                                    if (left_eye_inner.x - left_eye_outer.x) != 0:
                                        left_gaze = (left_iris.x - left_eye_outer.x) / (left_eye_inner.x - left_eye_outer.x)
                                        if left_gaze < 0.2 or left_gaze > 0.8:
                                            events["is_looking_away"] = True
                                            create_proctoring_event(db, "LOOKING_AWAY", username)
                
                await websocket.send_json({"persons": persons, "events": events})

            elif message_type == "audio_event":
                if payload.get("event") == "SPEECH_DETECTED":
                    create_proctoring_event(db, "SPEECH_DETECTED", username)

    except WebSocketDisconnect:
        print(f"Client '{username}' disconnected")
    except Exception as e:
        print(f"An error occurred: {e}")
    finally:
        db.close()
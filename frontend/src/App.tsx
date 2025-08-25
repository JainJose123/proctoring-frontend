import { useRef, useEffect, useState } from 'react';
import Webcam from 'react-webcam';
import useWebSocket, { ReadyState } from 'react-use-websocket';
import './App.css';

// ====================================================================
// Proctoring Component
// ====================================================================
const ProctoringComponent = ({ token, onLogout }: { token: string; onLogout: () => void }) => {
  const webcamRef = useRef<Webcam>(null);
  const [boxes, setBoxes] = useState<any[]>([]);
  const [alertMessage, setAlertMessage] = useState('');
  const audioAlertTimer = useRef<NodeJS.Timeout | null>(null);
  const WS_URL = `ws://localhost:8000/ws/analysis?token=${token}`;

  const { lastJsonMessage, sendJsonMessage, readyState } = useWebSocket(WS_URL, {
    onOpen: () => console.log('WebSocket connection opened'),
    onClose: () => console.log('WebSocket disconnected'),
    onError: (event) => console.error('WebSocket error:', event),
  });

  // Handle incoming CV analysis from backend
  useEffect(() => {
    if (lastJsonMessage) {
      const result = lastJsonMessage as any;
      if (result.persons) {
        setBoxes(result.persons);
      }
      
      let newAlert = '';
      if (result.events?.is_talking) {
        newAlert = 'ALERT: Lip Movement Detected!';
      } else if (result.events?.is_looking_away) {
        newAlert = 'ALERT: Looking Away From Screen!';
      }
      
      if (newAlert && !audioAlertTimer.current) {
        setAlertMessage(newAlert);
      } else if (!newAlert && !audioAlertTimer.current) {
        setAlertMessage('');
      }
    }
  }, [lastJsonMessage]);

  // Periodically send video frames to backend
  useEffect(() => {
    const interval = setInterval(() => {
      if (readyState === ReadyState.OPEN && webcamRef.current) {
        const imageSrc = webcamRef.current.getScreenshot();
        if (imageSrc) {
          sendJsonMessage({ type: 'video_frame', image: imageSrc });
        }
      }
    }, 500);
    return () => clearInterval(interval);
  }, [readyState, sendJsonMessage]);

  // Client-side Voice Activity Detection (VAD)
  useEffect(() => {
    let audioContext: AudioContext | null = null;
    let stream: MediaStream | null = null;

    const setupAudio = async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        audioContext = new AudioContext();
        const analyser = audioContext.createAnalyser();
        const microphone = audioContext.createMediaStreamSource(stream);
        const scriptProcessor = audioContext.createScriptProcessor(2048, 1, 1);

        analyser.smoothingTimeConstant = 0.8;
        analyser.fftSize = 1024;
        microphone.connect(analyser);
        analyser.connect(scriptProcessor);
        scriptProcessor.connect(audioContext.destination);

        scriptProcessor.onaudioprocess = () => {
          const array = new Uint8Array(analyser.frequencyBinCount);
          analyser.getByteFrequencyData(array);
          const average = array.reduce((a, b) => a + b, 0) / array.length;

          if (average > 25) { // Sensitivity threshold
            if (readyState === ReadyState.OPEN) {
              sendJsonMessage({ type: 'audio_event', event: 'SPEECH_DETECTED' });
              
              setAlertMessage("ALERT: Voice Detected!");
              if (audioAlertTimer.current) clearTimeout(audioAlertTimer.current);
              audioAlertTimer.current = setTimeout(() => {
                setAlertMessage('');
                audioAlertTimer.current = null;
              }, 2000);
            }
          }
        };
      } catch (err) {
        console.error("Error accessing microphone:", err);
        setAlertMessage("Microphone access denied.");
      }
    };
    
    setupAudio();

    return () => {
      if (stream) stream.getTracks().forEach(track => track.stop());
      if (audioContext) audioContext.close();
      if (audioAlertTimer.current) clearTimeout(audioAlertTimer.current);
    };
  }, [readyState, sendJsonMessage]);

  return (
    <div>
      <div className="header">
        <h1>Real-Time Proctoring Analysis</h1>
        <button onClick={onLogout} className="logout-button">Logout</button>
      </div>
      <div className="video-container">
        <Webcam
          audio={false}
          ref={webcamRef}
          screenshotFormat="image/jpeg"
          className="webcam"
        />
        <div className="overlay">
          {boxes.map((person, index) => {
            const [x1, y1, x2, y2] = person.bbox;
            return (
              <div
                key={index}
                className={`bounding-box ${person.is_target ? 'target' : 'other'}`}
                style={{
                  left: `${x1}px`, top: `${y1}px`,
                  width: `${x2 - x1}px`, height: `${y2 - y1}px`,
                }}
              />
            );
          })}
        </div>
      </div>
      {alertMessage && <div className="alert-message">{alertMessage}</div>}
    </div>
  );
};

// ====================================================================
// Login Component
// ====================================================================
const LoginComponent = ({ setToken }: { setToken: (token: string) => void }) => {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    const formBody = new URLSearchParams({ username, password });
    try {
      const response = await fetch('http://localhost:8000/token', {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: formBody,
      });
      if (!response.ok) throw new Error('Login failed');
      const data = await response.json();
      setToken(data.access_token);
    } catch (err) {
      setError('Invalid username or password.');
    }
  };

  return (
    <div className="login-container">
      <form onSubmit={handleLogin}>
        <h2>Login</h2>
        <input type="text" placeholder="Username" value={username} onChange={(e) => setUsername(e.target.value)} required />
        <input type="password" placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        <button type="submit">Login</button>
        {error && <p className="error">{error}</p>}
        <p className="info">First time? Register using an API tool like Postman, then log in.</p>
      </form>
    </div>
  );
};

// ====================================================================
// Main App Component
// ====================================================================
function App() {
  const [token, setToken] = useState<string | null>(localStorage.getItem('proctoring-token'));

  const handleSetToken = (newToken: string) => {
    localStorage.setItem('proctoring-token', newToken);
    setToken(newToken);
  };

  const handleLogout = () => {
    localStorage.removeItem('proctoring-token');
    setToken(null);
  };

  return (
    <div className="app-container">
      {token ? <ProctoringComponent token={token} onLogout={handleLogout} /> : <LoginComponent setToken={handleSetToken} />}
    </div>
  );
}

export default App;
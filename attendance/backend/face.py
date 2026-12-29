import base64, os
import cv2
import numpy as np

DIR = os.path.join(os.path.dirname(__file__), "models_ai")
DET = os.path.join(DIR, "face_detection_yunet_2023mar.onnx")
REC = os.path.join(DIR, "face_recognition_sface_2021dec.onnx")

def embeddings(data_url):
    """Return one normalised 128-number vector per face in the image."""
    raw = base64.b64decode(data_url.split(",")[-1])
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Invalid image")
    det = cv2.FaceDetectorYN.create(DET, "", (img.shape[1], img.shape[0]), 0.85)
    rec = cv2.FaceRecognizerSF.create(REC, "")
    _, faces = det.detect(img)
    out = []
    for f in (faces if faces is not None else []):
        v = rec.feature(rec.alignCrop(img, f)).flatten()
        out.append(v / np.linalg.norm(v))
    return out

def best_match(vector, students, threshold=0.40):
    best, score = None, threshold
    for s in students:
        for known in s.faces or []:
            value = float(np.dot(vector, known))
            if value > score:
                best, score = s, value
    return best

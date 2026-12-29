import os, urllib.request
from face import DIR, DET, REC
BASE = "https://github.com/opencv/opencv_zoo/raw/main/models/"
os.makedirs(DIR, exist_ok=True)
for path, folder in ((DET, "face_detection_yunet"), (REC, "face_recognition_sface")):
    if not os.path.exists(path):
        print("Downloading", os.path.basename(path))
        urllib.request.urlretrieve(f"{BASE}{folder}/{os.path.basename(path)}", path)

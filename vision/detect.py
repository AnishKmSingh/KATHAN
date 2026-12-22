import os
import sys
import json
import cv2
import torch
import numpy as np
import timm
from torchvision import transforms
from ultralytics import YOLO
import torch.nn as nn
import logging

logging.getLogger("ultralytics").setLevel(logging.ERROR)
os.environ["YOLO_VERBOSE"] = "False"

from pathlib import Path
from collections import defaultdict
SEQUENCE_LENGTH = 64
STRIDE = 32
FRAME_SKIP = 5
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
class AnomalyDetectionModel(nn.Module):

    def __init__(self):
        super().__init__()
        self.bigru = nn.GRU(
            input_size=1280,
            hidden_size=192,
            batch_first=True,
            bidirectional=True
        )
        self.attention = nn.MultiheadAttention(
            embed_dim=384,
            num_heads=8,
            batch_first=True
        )
        self.dropout = nn.Dropout(0.5)
        self.fc1 = nn.Linear(384, 128)
        self.bn1 = nn.BatchNorm1d(128)
        self.relu = nn.ReLU()
        self.fc2 = nn.Linear(128, 1)

    def forward(self, x):
        if self.training:
            noise = torch.randn_like(x) * 0.01
            x = x + noise

        gru_out, _ = self.bigru(x)
        attended, attention_weights = self.attention(gru_out, gru_out, gru_out)
        attention_vector, _ = attended.max(dim=1)
        residual_vector, _ = gru_out.max(dim=1)
        fused = attention_vector + residual_vector
        fused = self.dropout(fused)
        fused = self.fc1(fused)
        fused = self.bn1(fused)
        fused = self.relu(fused)
        fused = self.dropout(fused)
        logits = self.fc2(fused)
        return logits, attention_weights


transform = transforms.Compose([

    transforms.ToPILImage(),

    transforms.Resize((224,224)),

    transforms.ToTensor(),

    transforms.Normalize(

        mean=[0.485,0.456,0.406],

        std=[0.229,0.224,0.225]

    )

])

TARGET_CLASSES = [0, 1, 2, 3, 5, 7]
import base64

ROOT = Path(__file__).resolve().parent / "models"


def jpeg(frame):
    return base64.b64encode(cv2.imencode(".jpg", frame)[1]).decode()


def load():
    global model, detector, encoder, yunet, sface
    torch.set_num_threads(min(os.cpu_count() or 2, 5))
    model = AnomalyDetectionModel()
    model.load_state_dict(torch.load(ROOT / "final_anomaly_model.pth", weights_only=True, map_location="cpu"))
    model.to(DEVICE).eval()
    detector = YOLO(str(ROOT / "yolov8n.pt"))
    encoder = timm.create_model("efficientnet_b0", pretrained=True, num_classes=0).to(DEVICE).eval()
    yunet = cv2.FaceDetectorYN.create(str(ROOT / "yunet.onnx"), "", (320, 320), 0.88)
    sface = cv2.FaceRecognizerSF.create(str(ROOT / "sface.onnx"), "")


def features(frames):
    crops = []
    for frame, pred in zip(frames, detector.predict(frames, verbose=False, device=DEVICE, classes=TARGET_CLASSES)):
        best, crop = 0, frame
        for x, y, r, b, conf, cls in pred.boxes.data.cpu().tolist():
            score = (r-x)*(b-y)*conf
            if score > best and min(r-x, b-y) >= 1:
                best, crop = score, frame[int(y):int(b), int(x):int(r)]
        crops.append(transform(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)))
    return encoder(torch.stack(crops).to(DEVICE)).cpu()


def face(frame):
    h, w = frame.shape[:2]
    if min(w,h) < 48:
        return None
    yunet.setInputSize((w,h))
    found = yunet.detect(frame)[1]
    if found is None or len(found) != 1:
        return None
    f = found[0]
    x,y,a,b = map(int,f[:4])
    if min(a,b) < 48 or min(x,y)<0 or x+a>w or y+b>h or abs(f[4]-f[6]) < 16:
        return None
    if cv2.Laplacian(frame[y:y+b,x:x+a],cv2.CV_64F).var() < 45:
        return None
    return sface.feature(sface.alignCrop(frame,f)).copy()


def annotated(frame, box, number):
    image = frame.copy()
    x,y,r,b = box
    cv2.ellipse(image, ((x+r)//2,(y+b)//2), ((r-x)//2,(b-y)//2), 0,0,360,(0,200,255),2)
    cv2.putText(image, f"Track {number}", (x,max(16,y-4)),0,.48,(0,200,255),2)
    return jpeg(image)


def contextual(cap, peak, fps, photo):
    ref = face(cv2.imread(str(photo))) if photo else None
    tracker = YOLO(str(ROOT / "yolov8n.pt"))
    start = max(0,peak-round(fps*10))
    cap.set(cv2.CAP_PROP_POS_FRAMES,start)
    tracks = defaultdict(list)
    raw = {}
    for i in range(start,peak+round(fps*5)+1):
        if not cap.grab():
            break
        if (i-peak) % max(1,round(fps/5)):
            continue
        ok, frame = cap.retrieve()
        if not ok:
            continue
        scale = min(1,960/frame.shape[1])
        if scale<1:
            frame = cv2.resize(frame,None,fx=scale,fy=scale)
        raw[i] = frame
        boxes = tracker.track(frame,persist=True,classes=[0],tracker="bytetrack.yaml",
                              device=DEVICE,conf=.10,verbose=False)[0].boxes
        if boxes.id is None:
            continue
        for number, coords in zip(boxes.id.int().tolist(),boxes.xyxy.int().tolist()):
            tracks[number].append((i,coords))
    candidates = []
    for number, rows in tracks.items():
        nearest = min(rows,key=lambda row: abs(row[0]-peak))
        if len(rows)<2 or abs(nearest[0]-peak)>fps*4:
            continue
        candidates.append((abs(nearest[0]-peak),-len(rows),number,rows,nearest))
    results = []
    for _,__,number,rows,(idx,box) in sorted(candidates)[:8]:
        label = "No reference" if not photo else "Insufficient face quality"
        scores = []
        if ref is not None:
            for i,(x,y,r,b) in rows[::max(1,len(rows)//14)]:
                if b-y<85 or r-x<48:
                    continue
                vector = face(raw[i][y:y+int(.55*(b-y)),x:r])
                if vector is not None:
                    scores.append(sface.match(ref,vector,cv2.FaceRecognizerSF_FR_COSINE))
            if len(scores)>=3:
                if min(scores)>.5:
                    label = "Possible similarity"
                elif max(scores)<.25:
                    label = "Low similarity"
                else:
                    label = "Inconclusive"
        earlier = [row for row in rows if row[0] < idx-fps*.5]
        before = None
        if earlier:
            j,area = min(earlier,key=lambda row:abs(row[0]-idx+fps*3))
            before = annotated(raw[j],area,number)
        results.append(dict(track=number, image=annotated(raw[idx],box,number), before=before, comparison=label))
    return dict(tracks=results, scene=jpeg(raw[peak]) if peak in raw else None,
                reference_clear=ref is not None, truncated=len(candidates)>8)


@torch.inference_mode()
def analyse(video, photo=None, progress=lambda n: None):
    cap = cv2.VideoCapture(str(video),cv2.CAP_FFMPEG)
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not 0 < fps <= 240 or count > 180000 or cap.get(3)*cap.get(4)>9000000:
            raise ValueError("Unsupported recording")
        seq, batch = [], []
        i = 0
        while cap.grab():
            if i % FRAME_SKIP == 0:
                ok,frame = cap.retrieve()
                if not ok:
                    raise ValueError("Failed to decode frame")
                batch.append(frame)
                if len(batch)==8:
                    seq.append(features(batch))
                    batch.clear()
                    progress(min(92,int(92*i/max(1,count))))
            i+=1
            if i>180000:
                raise ValueError("Recording too long")
        if i==0 or i<count-2:
            raise ValueError("Incomplete recording")
        if batch:
            seq.append(features(batch))
        data = torch.cat(seq)
        last = len(data)-SEQUENCE_LENGTH
        if last<0:
            return dict(status="Too short for a complete model window",tracks=[])
        starts = sorted(set(range(0,last+1,STRIDE)) | {last})
        ranked = []
        for start in starts:
            pred, att = model(data[start:start+SEQUENCE_LENGTH].unsqueeze(0).to(DEVICE))
            score = pred.sigmoid().item()
            ranked.append((score,start,int(att[0].mean(dim=0).argmax())))
        if max(ranked)[0]<=.5:
            return dict(status="No window above the anomaly threshold",tracks=[])
        progress(95)
        # Attention may peak on an occluded frame. Check
        # other distinct flagged intervals before giving up.
        checked = []
        fallback = None
        for score, start, offset in sorted(ranked, reverse=True):
            if score <= .5 or len(checked) >= 3:
                break
            if any(abs(start-old)<STRIDE for old in checked):
                continue
            checked.append(start)
            candidate = contextual(cap,(start+offset)*FRAME_SKIP,fps,photo)
            if fallback is None:
                fallback = candidate
            if candidate["tracks"]:
                return dict(status="Anomaly flagged for review", **candidate)
        return dict(status="Anomaly flagged for review", **fallback)
    finally:
        cap.release()


if __name__ == "__main__":
    load()
    result = analyse(sys.argv[1],sys.argv[2] if len(sys.argv)>2 else None)
    print(json.dumps(result))

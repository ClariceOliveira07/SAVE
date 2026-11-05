import json
import os
import sys
from pathlib import Path

os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", "40000000")

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
UPLOAD_ROOT = (PROJECT_ROOT / "storage" / "app" / "private" / "food-scans").resolve()
MODEL_PATH = Path(__file__).resolve().parent / "models" / "food-objects-coco-int8.onnx"
MAX_IMAGE_BYTES = 10 * 1024 * 1024
ALLOWED_FORMATS = {".jpg", ".jpeg", ".png", ".webp"}
INPUT_SIZE = 640
CONFIDENCE_THRESHOLD = 0.35
NMS_THRESHOLD = 0.45
FOOD_CLASSES = {
    46: ("Banana", "Frutas"),
    47: ("Maçã", "Frutas"),
    48: ("Sanduíche", "Preparados"),
    49: ("Laranja", "Frutas"),
    50: ("Brócolis", "Legumes"),
    51: ("Cenoura", "Legumes"),
    52: ("Hot dog", "Preparados"),
    53: ("Pizza", "Preparados"),
    54: ("Donut", "Preparados"),
    55: ("Bolo", "Preparados"),
}


def respond(payload: dict, exit_code: int = 0) -> int:
    print(json.dumps(payload, ensure_ascii=False))
    return exit_code


def detect_foods(image: np.ndarray) -> list[dict]:
    if not MODEL_PATH.is_file():
        raise FileNotFoundError("Modelo de detecção não instalado.")

    height, width = image.shape[:2]
    scale = min(INPUT_SIZE / height, INPUT_SIZE / width)
    resized_width = max(1, int(width * scale))
    resized_height = max(1, int(height * scale))
    resized = cv2.resize(image, (resized_width, resized_height)).astype(np.float32)
    canvas = np.full((INPUT_SIZE, INPUT_SIZE, 3), 114, dtype=np.float32)
    canvas[:resized_height, :resized_width] = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)

    network = cv2.dnn.readNet(str(MODEL_PATH))
    network.setInput(canvas.transpose(2, 0, 1)[np.newaxis, ...])
    predictions = network.forward(network.getUnconnectedOutLayersNames())[0][0]
    predictions = predictions.copy()

    grids = []
    expanded_strides = []
    for stride in (8, 16, 32):
        grid_size = INPUT_SIZE // stride
        grid_x, grid_y = np.meshgrid(np.arange(grid_size), np.arange(grid_size))
        grids.append(np.stack((grid_x, grid_y), axis=2).reshape(-1, 2))
        expanded_strides.append(np.full((grid_size * grid_size, 1), stride))

    grid = np.concatenate(grids, axis=0)
    stride_values = np.concatenate(expanded_strides, axis=0)
    predictions[:, :2] = (predictions[:, :2] + grid) * stride_values
    predictions[:, 2:4] = np.exp(np.clip(predictions[:, 2:4], -20, 20)) * stride_values

    class_probabilities = predictions[:, 5:]
    class_ids = np.argmax(class_probabilities, axis=1)
    scores = predictions[:, 4] * class_probabilities[np.arange(len(class_ids)), class_ids]
    allowed = np.isin(class_ids, tuple(FOOD_CLASSES)) & (scores >= CONFIDENCE_THRESHOLD)
    candidate_indices = np.flatnonzero(allowed)

    kept_indices = []
    for class_id in np.unique(class_ids[candidate_indices]):
        class_indices = candidate_indices[class_ids[candidate_indices] == class_id]
        centers = predictions[class_indices, :2]
        sizes = predictions[class_indices, 2:4]
        boxes = np.column_stack((centers - sizes / 2, sizes)).astype(int).tolist()
        kept = cv2.dnn.NMSBoxes(
            boxes,
            scores[class_indices].astype(float).tolist(),
            CONFIDENCE_THRESHOLD,
            NMS_THRESHOLD,
        )
        if len(kept):
            kept_indices.extend(class_indices[np.asarray(kept).reshape(-1)].tolist())

    grouped = {}
    for index in kept_indices:
        name, category = FOOD_CLASSES[int(class_ids[index])]
        item = grouped.setdefault(name, {
            "name": name,
            "category": category,
            "estimated_quantity": 0,
            "packaging": None,
            "confidence": 0.0,
            "expiration_date": None,
            "barcode": None,
            "label_text": None,
        })
        item["estimated_quantity"] += 1
        item["confidence"] = max(item["confidence"], round(float(scores[index]), 4))

    return list(grouped.values())[:30]


def process_image(image_argument: str) -> dict:
    image_path = Path(image_argument).resolve(strict=True)

    try:
        image_path.relative_to(UPLOAD_ROOT)
    except ValueError as exception:
        raise ValueError("Caminho de imagem não permitido.") from exception

    if not image_path.is_file() or image_path.suffix.lower() not in ALLOWED_FORMATS:
        raise ValueError("Arquivo de imagem não permitido.")

    image_size = image_path.stat().st_size
    if image_size == 0 or image_size > MAX_IMAGE_BYTES:
        raise ValueError("Tamanho de imagem inválido.")

    encoded_image = np.fromfile(image_path, dtype=np.uint8)
    decoded_image = cv2.imdecode(encoded_image, cv2.IMREAD_UNCHANGED)
    if decoded_image is None:
        raise ValueError("Não foi possível ler a imagem.")

    height, width = decoded_image.shape[:2]
    if width <= 0 or height <= 0 or width * height > 40_000_000:
        raise ValueError("Dimensões de imagem não permitidas.")

    channels = 1 if decoded_image.ndim == 2 else int(decoded_image.shape[2])
    if channels == 1:
        color_image = cv2.cvtColor(decoded_image, cv2.COLOR_GRAY2BGR)
    elif channels == 3:
        color_image = decoded_image
    elif channels == 4:
        color_image = cv2.cvtColor(decoded_image, cv2.COLOR_BGRA2BGR)
    else:
        raise ValueError("Número de canais de imagem não suportado.")

    items = detect_foods(color_image)

    return {
        "items": items,
        "image": {
            "width": int(width),
            "height": int(height),
            "channels": channels,
            "format": image_path.suffix.lower().lstrip("."),
            "size_bytes": image_size,
        },
        "processing": {
            "engine": "OpenCV",
            "version": cv2.__version__,
            "recognized_foods": bool(items),
            "model": "OpenCV Zoo YOLOX COCO INT8",
        },
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(respond({"error": "Informe uma única imagem para processamento."}, 2))

    try:
        sys.exit(respond(process_image(sys.argv[1])))
    except Exception:
        sys.exit(respond({"error": "Não foi possível processar a imagem."}, 1))
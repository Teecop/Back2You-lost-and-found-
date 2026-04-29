from sentence_transformers import SentenceTransformer
from PIL import Image
import numpy as np

model = SentenceTransformer('clip-ViT-B-32')  # downloads once, ~350MB

def get_item_vector(image_path, text):
    img_vec = model.encode(Image.open(image_path).convert("RGB"))
    txt_vec = model.encode(text)
    # 60% image, 40% text
    combined = 0.6 * img_vec + 0.4 * txt_vec
    return combined

def compute_match_score(lost_img_path, lost_text, found_img_path, found_text):
    lost_vec = get_item_vector(lost_img_path, lost_text)
    found_vec = get_item_vector(found_img_path, found_text)
    
    # Cosine similarity
    score = np.dot(lost_vec, found_vec) / (np.linalg.norm(lost_vec) * np.linalg.norm(found_vec))
    return round(float(score) * 100, 2)  # returns e.g. 97.5
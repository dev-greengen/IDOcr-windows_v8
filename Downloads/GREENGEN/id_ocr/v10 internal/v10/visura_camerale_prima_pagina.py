#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Folder watcher for Visura Camerale Prima Pagina (Chamber of Commerce Registration - First Page)
Watches a folder for new images and processes them automatically.
"""

import os
import json
import re
import gc
import time
import base64
from pathlib import Path
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from paddleocr import PaddleOCR
from llama_cpp import Llama
from transformers import AutoTokenizer
from PIL import Image
import tempfile

from log_manager import append_log_entry, format_terminal_output
import processing_status
from system_metrics import current_ram_percent


DOCUMENT_TYPE = "Visura Camerale - Prima Pagina"

# Path to local Phi3 model inside the distribution
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
LOCAL_MODEL_PATH = os.path.normpath(os.path.join(SCRIPT_DIR, "..", "documenti essenziali", "phi3_model_files", "phi3_mini_model.blob"))

ocr = None
phi3_model = None
tokenizer = None
_models_initialized = False


def initialize_models():
    """Lazily initialize OCR and Phi3 model instances."""
    global ocr, phi3_model, tokenizer, _models_initialized

    if _models_initialized:
        return

    if ocr is None:
        print("Initializing PaddleOCR...")
        ocr = PaddleOCR(use_textline_orientation=True, lang='it')
        print("✓ PaddleOCR initialized")

    if phi3_model is None:
        print("Initializing Phi3 model...")
        if not os.path.exists(LOCAL_MODEL_PATH):
            raise FileNotFoundError(f"Phi3 model not found at {LOCAL_MODEL_PATH}")
        phi3_model = Llama(
            model_path=LOCAL_MODEL_PATH,
            n_ctx=4096,
            n_threads=4,
            verbose=False
        )
        tokenizer = AutoTokenizer.from_pretrained("microsoft/phi-3-mini-4k-instruct", trust_remote_code=True)
        print("✓ Phi3 model initialized")

    _models_initialized = True


def reset_models():
    global ocr, phi3_model, tokenizer, _models_initialized
    if phi3_model is not None:
        close_fn = getattr(phi3_model, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass
    ocr = None
    phi3_model = None
    tokenizer = None
    _models_initialized = False
    gc.collect()

def resize_image(image_path, max_dimension=1024):
    """Resize image to reduce RAM usage"""
    img = Image.open(image_path)
    width, height = img.size
    
    if max(width, height) > max_dimension:
        if width > height:
            new_width = max_dimension
            new_height = int(height * (max_dimension / width))
        else:
            new_height = max_dimension
            new_width = int(width * (max_dimension / height))
        
        img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)
        temp_path = tempfile.NamedTemporaryFile(suffix='.png', delete=False).name
        img.save(temp_path)
        img.close()
        return temp_path, (width / new_width, height / new_height)
    else:
        return image_path, (1.0, 1.0)

def extract_text_from_image(image_path):
    """Extract text from image using PaddleOCR"""
    try:
        initialize_models()
        resized_path, scale_factor = resize_image(image_path, max_dimension=1024)
        result = ocr.predict(resized_path)
        
        extracted_text_lines = []
        if result and isinstance(result, list) and len(result) > 0 and isinstance(result[0], dict):
            page_info = result[0]
            rec_texts = page_info.get('rec_texts', [])
            extracted_text_lines = rec_texts
        
        # Clean up
        if resized_path != image_path and os.path.exists(resized_path):
            os.unlink(resized_path)
        gc.collect()
        
        return "\n".join(extracted_text_lines)
    except Exception as e:
        print(f"Error during OCR: {e}")
        return ""

def create_prompt_visura_camerale_prima_pagina(ocr_text):
    """Create prompt for Visura Camerale first page"""
    system_msg = "You are a helpful assistant that extracts structured data from text."
    
    header = "===== Start of Instructions =====\n"
    header += "You are an assistant that maps the OCR text of an Italian Chamber of Commerce registration document (Visura Camerale) FIRST PAGE into JSON with the following fields:\n"
    header += "[\"Ragione sociale\",\"P.IVA\",\"REA\",\"Cognome\",\"Nome\",\"Nome Azienda\",\"Data di nascita\",\"Comune di Nascita\",\"Provincia (Nascita)\",\"Via\",\"Numero civico\",\"Comune (Residenza)\",\"CAP\",\"Provincia (Residenza)\"].\n\n"
    header += "Rules: only valid JSON; dates in DD.MM.YYYY or DD/MM/YYYY format (convert to DD.MM.YYYY); P.IVA is 11 digits; REA format is XX-XXXXXX (province code and number); Provincia codes are 2-letter uppercase (e.g., RM, BA, MI); CAP is 5-digit postal code; Numero civico can include ranges (e.g., 21-23).\n"
    header += "If a field is missing, use null. Respond ONLY with JSON and if you are unsure, leave the value null.\n"
    header += "===== End of Instructions =====\n\n"
    
    ocr_section = f"===== Start of OCR Text =====\n{ocr_text}\n===== End of OCR Text =====\n\n"
    
    json_format = "===== Start JSON format to follow =====\n"
    json_format += "{\n"
    json_format += "  \"Ragione sociale\": \"<company name (full legal name), if available otherwise null>\",\n"
    json_format += "  \"P.IVA\": \"<VAT number (11 digits), if available otherwise null>\",\n"
    json_format += "  \"REA\": \"<Economic Administrative Repertoire number (format: XX-XXXXXX), if available otherwise null>\",\n"
    json_format += "  \"Cognome\": \"<legal representative's surname, if available otherwise null>\",\n"
    json_format += "  \"Nome\": \"<legal representative's name, if available otherwise null>\",\n"
    json_format += "  \"Nome Azienda\": \"<company name (may be abbreviated), if available otherwise null>\",\n"
    json_format += "  \"Data di nascita\": \"<date of birth in dd.mm.yyyy format (convert from any format), if available otherwise null>\",\n"
    json_format += "  \"Comune di Nascita\": \"<place of birth (city name), if available otherwise null>\",\n"
    json_format += "  \"Provincia (Nascita)\": \"<province code for birth place (2 letters uppercase), if available otherwise null>\",\n"
    json_format += "  \"Via\": \"<street name and type (registered office address), if available otherwise null>\",\n"
    json_format += "  \"Numero civico\": \"<civic number (can include ranges like 21-23), if available otherwise null>\",\n"
    json_format += "  \"Comune (Residenza)\": \"<municipality/city of registered office, if available otherwise null>\",\n"
    json_format += "  \"CAP\": \"<postal code (5 digits), if available otherwise null>\",\n"
    json_format += "  \"Provincia (Residenza)\": \"<province code for registered office (2 letters uppercase), if available otherwise null>\"\n"
    json_format += "}\n"
    json_format += "===== End JSON format to follow ====="
    
    return system_msg, header + ocr_section + json_format

def map_ocr_to_json(ocr_text, fiscal_code=None):
    """Map OCR text to JSON using Phi3"""
    initialize_models()
    system_msg, user_prompt = create_prompt_visura_camerale_prima_pagina(ocr_text)
    
    formatted_prompt = f"<|system|>\n{system_msg}<|end|>\n<|user|>\n{user_prompt}<|end|>\n<|assistant|>\n"
    
    response = phi3_model(
        formatted_prompt,
        max_tokens=2000,
        temperature=0.1,
        top_p=0.9,
        stop=["<|end|>", "<|user|>", "<|assistant|>"],
        echo=False
    )
    
    response_text = response['choices'][0]['text'] if 'choices' in response and len(response['choices']) > 0 else str(response)
    gc.collect()
    
    # Extract JSON from response
    json_match = re.search(r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}', response_text, re.DOTALL)
    if json_match:
        json_str = json_match.group(0)
        json_str = json_str.replace("null", "\"\"")
        json_str = re.sub(r',\s*}', '}', json_str)
        json_str = re.sub(r',\s*\n\s*}', '\n}', json_str)
        try:
            parsed_json = json.loads(json_str)
            if fiscal_code:
                parsed_json["Codice fiscale"] = fiscal_code
            else:
                parsed_json["Codice fiscale"] = None
            
            for key in parsed_json:
                if parsed_json[key] == "":
                    parsed_json[key] = None
            return json.dumps(parsed_json, indent=2, ensure_ascii=False)
        except json.JSONDecodeError:
            return json_str
    return response_text

def search_fiscal_code(ocr_text):
    """Search for fiscal code in OCR text"""
    fiscal_code_pattern = r'[A-Z]{6}[0-9LMNPQRSTUV]{2}[ABCDEHLMPRST]{1}[0-9LMNPQRSTUV]{2}[A-Z]{1}[0-9LMNPQRSTUV]{3}[A-Z]{1}'
    match = re.search(fiscal_code_pattern, ocr_text)
    return match.group() if match else None


def process_document(image_path, include_base64=True, log_steps=False, log_func=None):
    """
    Run the OCR → Phi3 mapping pipeline for a Visura Camerale first page image.

    Returns a tuple of (parsed_json_dict, raw_ocr_text).
    """
    def _log(msg: str) -> None:
        if log_func:
            log_func(msg)
        else:
            print(msg)

    if log_steps:
        _log("Step 1: Extracting text with OCR...")
    ocr_text = extract_text_from_image(image_path)

    if not ocr_text:
        raise ValueError("No text extracted from image")

    fiscal_code = search_fiscal_code(ocr_text)

    if log_steps:
        _log("Step 2: Mapping to structured JSON with Phi3...")
    json_result = map_ocr_to_json(ocr_text, fiscal_code=fiscal_code)

    image_base64 = None
    if include_base64:
        if log_steps:
            _log("Step 3: Encoding image to base64...")
        with open(image_path, 'rb') as img_file:
            image_base64 = base64.b64encode(img_file.read()).decode('utf-8')

    try:
        parsed_json = json.loads(json_result)
    except json.JSONDecodeError:
        parsed_json = {"raw_output": json_result}

    if include_base64 and image_base64 is not None:
        parsed_json["image_base64"] = image_base64

    return parsed_json, ocr_text

def process_image(image_path, entry_id=None):
    """Process a single image file"""
    log_messages = []
    ram_start = current_ram_percent()
    ram_end = None

    def _metrics():
        nonlocal ram_end
        if ram_end is None:
            ram_end = current_ram_percent()
        metrics = {"ram_start": ram_start, "ram_end": ram_end}
        if ram_start is not None and ram_end is not None:
            metrics["ram_average"] = (ram_start + ram_end) / 2
        return metrics

    def log(message: str) -> None:
        print(message)
        log_messages.append(message)

    log(f"\n{'='*60}")
    log(f"Processing: {os.path.basename(image_path)}")
    log(f"{'='*60}")

    if entry_id:
        processing_status.update_entry(entry_id, "processing", "Processing image")

    try:
        parsed_json, ocr_text = process_document(image_path, include_base64=True, log_steps=True, log_func=log)
        fiscal_code = parsed_json.get("Codice fiscale")
    except ValueError as e:
        log(f"✗ {e}")
        if entry_id:
            processing_status.update_entry(entry_id, "error", str(e))
        append_log_entry(
            {
                "document_type": DOCUMENT_TYPE,
                "image_path": image_path,
                "status": "error",
                "error": str(e),
                "terminal_output": format_terminal_output(log_messages),
                "job_id": entry_id,
                **_metrics(),
            }
        )
        return
    except Exception as e:
        log(f"✗ Unexpected error: {e}")
        if entry_id:
            processing_status.update_entry(entry_id, "error", str(e))
        append_log_entry(
            {
                "document_type": DOCUMENT_TYPE,
                "image_path": image_path,
                "status": "error",
                "error": str(e),
                "terminal_output": format_terminal_output(log_messages),
                "job_id": entry_id,
                **_metrics(),
            }
        )
        return
    else:
        base_name = Path(image_path).stem
        output_dir = os.path.dirname(image_path)

        json_path = os.path.join(output_dir, f"{base_name}_result.json")
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(parsed_json, f, indent=2, ensure_ascii=False)
        log(f"✓ JSON saved: {json_path}")

        txt_path = os.path.join(output_dir, f"{base_name}_raw.txt")
        with open(txt_path, 'w', encoding='utf-8') as f:
            f.write(ocr_text)
        log(f"✓ Raw OCR text saved: {txt_path}")

        log(f"✓ Processing complete for {os.path.basename(image_path)}")
        if entry_id:
            processing_status.update_entry(entry_id, "completed", "Completed")
        append_log_entry(
            {
                "document_type": DOCUMENT_TYPE,
                "image_path": image_path,
                "json_path": json_path,
                "raw_text_path": txt_path,
                "status": "success",
                "codice_fiscale": fiscal_code,
                "terminal_output": format_terminal_output(log_messages),
                "job_id": entry_id,
                **_metrics(),
            }
        )
    finally:
        ram_end = current_ram_percent() if ram_end is None else ram_end
        reset_models()

class ImageHandler(FileSystemEventHandler):
    """Handler for new image files"""
    def __init__(self):
        self.processed_files = set()
    
    def on_created(self, event):
        if event.is_directory:
            return
        
        file_path = event.src_path
        if file_path.lower().endswith(('.png', '.jpg', '.jpeg')):
            # Wait a bit for file to be fully written
            time.sleep(1)
            if file_path not in self.processed_files:
                entry_id = processing_status.queue_entry(DOCUMENT_TYPE, file_path)
                self.processed_files.add(file_path)
                try:
                    process_image(file_path, entry_id=entry_id)
                except Exception as e:
                    print(f"✗ Error processing {file_path}: {e}")

def main():
    # Get the directory where the script is located
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
    
    # Create/use a "watch" folder in the same directory as the script
    watch_folder = os.path.join(SCRIPT_DIR, "watch")
    
    # Create the watch folder if it doesn't exist
    if not os.path.isdir(watch_folder):
        os.makedirs(watch_folder)
        print(f"Created watch folder: {watch_folder}")
    
    print(f"\n{'='*60}")
    print(f"Watching folder: {watch_folder}")
    print(f"Document type: Visura Camerale - Prima Pagina")
    print(f"{'='*60}")
    print("\nWaiting for new images... (Press Ctrl+C to stop)\n")
    print(f"Drop image files into: {watch_folder}\n")
    
    event_handler = ImageHandler()
    observer = Observer()
    observer.schedule(event_handler, watch_folder, recursive=False)
    observer.start()
    
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n\nStopping folder watcher...")
        observer.stop()
    
    observer.join()
    print("Done.")

if __name__ == "__main__":
    initialize_models()
    main()


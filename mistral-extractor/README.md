# Mistral Two-Pass OCR Extractor

This pipeline extracts handwritten student answers, complex math equations (LaTeX), and hand-drawn diagrams from raw PDF assignments and structures them into a clean, machine-readable JSON format. It is specifically designed to handle messy academic papers where traditional OCR engines fail.

## How It Works (The Two-Pass Architecture)

This extractor uses a "Two-Pass" multimodal architecture to guarantee strict JSON enforcement while preserving complex spatial layouts and diagrams.

### Pass 1: OCR & Diagram Extraction (`mistral-ocr-latest`)
- The raw PDF is uploaded to Mistral's Document Understanding API.
- The OCR engine transcribes all handwriting and math into perfectly formatted Markdown (with LaTeX).
- It automatically crops out any graphs or diagrams it detects on the page and returns them as high-resolution `base64` image strings, embedding Markdown image tags (e.g., `![img-0.jpeg]`) in the text to denote their physical location.
- *Note on batching:* To prevent files from overwriting each other when processing entire classrooms of PDFs, the script dynamically prefixes all extracted image filenames with the name of the source PDF before saving them to disk.

### Pass 2: Visual Mapping & JSON Structuring (`pixtral-large-latest`)
- We construct a massive multimodal payload combining the raw OCR Markdown *and* the base64 JPEGs of every extracted diagram.
- We send this payload to Mistral's flagship Vision Model (`pixtral-large-latest`).
- Pixtral is instructed to read the text, map every question to its corresponding answer, and structure everything into a strict JSON schema.
- **How diagrams are accurately mapped:** Because OCR layout parsers occasionally hallucinate the spatial location of image tags, a blind text-LLM would incorrectly map images to the wrong questions. By upgrading Pass 2 to a Vision Model, Pixtral actually *looks* at the diagram. It verifies the Markdown tag's physical location *and* visually confirms the image content before assigning it to the question's `graphs_or_diagrams_referenced` array in the JSON.

---

## Getting Started

### Prerequisites
What you will need to integrate this pipeline:
- Python 3.8+
- A Mistral API Key (must have access to `mistral-ocr-latest` and `pixtral-large-latest`)

### Installation
1. Clone the repository.
2. Install the required Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Create a `.env` file in the root directory and add your API key:
   ```env
   MISTRAL_API_KEY=your_api_key_here
   ```

### Usage

**1. Extracting a PDF:**
To process a student's PDF and generate the structured `_mapped_results.json` along with their extracted JPEGs:
```bash
python mistral_two_pass_extractor.py
```
*(Note: Modify the bottom of the script to point to your specific PDF path, or wrap it in a loop for batch processing).*

**2. Visualizing the Output:**
To visualize the extracted JSON and verify the MathJax rendering and diagram placement, run the HTML generator:
```bash
python generate_html_report.py path/to/the_mapped_results.json
```
This will instantly generate a `_report.html` file right next to your JSON, correctly formatting all currency symbols and LaTeX equations.

---

## ⚡ Going to Production (Paid Tier Upgrades)
Because this pipeline was initially built using the **Free Tier** of the Mistral API, it contains built-in rate-limit protections. Once you attach a billing account to your Mistral dashboard, you can drastically speed up the pipeline by making the following changes in `mistral_two_pass_extractor.py`:

1. **Remove the Sleep Timer:**
   At the bottom of the script in the `batch_process_folder` function, delete or comment out this line:
   ```python
   time.sleep(5)  # Remove this!
   ```
   *(This was artificially slowing down the batch processing to prevent hitting the free tier's 1-request-per-second limit).*

2. **Run in Parallel (Multithreading):**
   Instead of a sequential `for` loop, you can use Python's `concurrent.futures.ThreadPoolExecutor` to process 5, 10, or 20 PDFs at the exact same time, reducing a 30-minute batch job down to a few minutes!

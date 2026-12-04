import json
import sys
import os
import re

def generate_html_report(json_path):
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    student_name = data.get("student_name", "Unknown Student")
    qa_pairs = data.get("qa_pairs", [])

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Extraction Report: {student_name}</title>
    
    <!-- MathJax Configuration to handle rendering flawlessly -->
    <script>
    MathJax = {{
      tex: {{
        inlineMath: [['\\\\(', '\\\\)']],
        displayMath: [['$$', '$$']]
      }},
      chtml: {{
        displayAlign: 'left' // Don't center block math, keep it aligned left
      }}
    }};
    </script>
    <script id="MathJax-script" async src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js"></script>
    
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            line-height: 1.6;
            color: #333;
            max-width: 900px;
            margin: 0 auto;
            padding: 2rem;
            background-color: #f9fafb;
        }}
        .header {{
            text-align: center;
            margin-bottom: 2rem;
            padding-bottom: 1rem;
            border-bottom: 2px solid #e5e7eb;
        }}
        .qa-card {{
            background: white;
            border-radius: 8px;
            padding: 1.5rem;
            margin-bottom: 1.5rem;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
            border: 1px solid #e5e7eb;
        }}
        .q-num {{
            font-size: 1.25rem;
            font-weight: bold;
            color: #2563eb;
            margin-bottom: 0.5rem;
            border-bottom: 1px solid #e5e7eb;
            padding-bottom: 0.25rem;
        }}
        .q-text {{
            font-weight: normal;
            margin-bottom: 1rem;
        }}
        .q-text p, .a-text p {{
            margin: 0.5rem 0;
        }}
        .a-text {{
            background-color: #f8fafc;
            padding: 1rem;
            border-radius: 4px;
            border-left: 4px solid #10b981;
        }}
        
        /* Reduce MathJax Block Padding */
        mjx-container[display="true"] {{
            margin: 0.2em 0 !important;
            padding: 0 !important;
        }}
        
        .images-section {{
            margin-top: 1rem;
            padding-top: 1rem;
            border-top: 1px dashed #e5e7eb;
        }}
        .images-section h4 {{
            margin-top: 0;
            color: #4b5563;
        }}
        .extracted-img {{
            max-width: 100%;
            height: auto;
            border: 1px solid #d1d5db;
            border-radius: 4px;
            margin-top: 0.5rem;
            margin-bottom: 1rem;
            box-shadow: 0 1px 2px rgba(0,0,0,0.05);
        }}
    </style>
</head>
<body>
    <div class="header">
        <h1>OCR Extraction Report</h1>
        <h3>Student: {student_name}</h3>
    </div>
"""

    def process_text(text):
        if not text:
            return ""
            
        # 0. Remove raw markdown image tags since we append images natively at the bottom
        text = re.sub(r'!\[.*?\]\(.*?\)', '', text)
        
        # 1. Clean up excessive line breaks around math
        text = text.replace("\n\n$$", "\n$$").replace("$$\n\n", "$$\n")
        
        def replace_inline_math(match):
            return r"\(" + match.group(1) + r"\)"
            
        # 2. Convert inline $$...$$
        text = re.sub(r'\$\$([^\n]+?)\$\$', replace_inline_math, text)
        
        # 3. Convert inline $...$ (if it doesn't cross newlines, protecting currency symbols!)
        text = re.sub(r'(?<!\$)\$([^\$\n]+?)\$(?!\$)', replace_inline_math, text)
        
        # Escape any remaining stray angle brackets so HTML doesn't break
        text = text.replace("<", "&lt;").replace(">", "&gt;")
        
        return text

    for qa in qa_pairs:
        q_num = qa.get("question_number", "")
        
        # Process and wrap text in <p> tags to isolate MathJax parsing per paragraph!
        q_text_raw = process_text(qa.get("question_text", ""))
        q_text_html = "".join([f"<p>{p.replace('\\n', '<br>')}</p>" for p in q_text_raw.split("\\n\\n") if p.strip()])
        
        a_text_raw = process_text(qa.get("answer_text", ""))
        a_text_html = "".join([f"<p>{p.replace('\\n', '<br>')}</p>" for p in a_text_raw.split("\\n\\n") if p.strip()])
        
        images = qa.get("graphs_or_diagrams_referenced", [])

        html_content += f"""
    <div class="qa-card">
        <div class="q-num">{q_num}</div>
        <div class="q-text"><strong>Q:</strong> {q_text_html}</div>
        <div class="a-text"><strong>Extracted Answer:</strong>{a_text_html}</div>
"""
        if images:
            html_content += """
        <div class="images-section">
            <h4>📎 Extracted Diagrams for this Question:</h4>
"""
            for img in images:
                html_content += f'<img class="extracted-img" src="{img}" alt="{img}" />\n'
            
            html_content += "</div>\n"
        
        html_content += "    </div>\n"

    html_content += """
</body>
</html>
"""

    output_path = json_path.replace(".json", "_report.html")
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html_content)
    
    print(f"Beautiful HTML report generated at: {output_path}")

if __name__ == "__main__":
    if len(sys.argv) > 1:
        generate_html_report(sys.argv[1])
    else:
        generate_html_report("231DS019_RushilMandavia_ResourceProvisioning_Assignment_mapped_results.json")

import streamlit as st
import yt_dlp
import os
import glob
import time
import re
import google.generativeai as genai
from moviepy.editor import VideoFileClip, TextClip, CompositeVideoClip, ImageClip, clips_array

# --- 🛠️ PILLOW FIX ---
import PIL.Image
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = PIL.Image.Resampling.LANCZOS
# ---------------------

st.set_page_config(page_title="ClipFlow Auto-Fix", page_icon="🔧", layout="wide")
st.markdown("""<style>.stApp { background-color: #0E1117; color: #FAFAFA; }</style>""", unsafe_allow_html=True)

# --- 🧠 SELF-HEALING BRAIN ---
def get_working_model():
    """Asks Google what models are available and picks one."""
    try:
        if 'GEMINI_API_KEY' not in st.secrets:
            return None
        
        genai.configure(api_key=st.secrets['GEMINI_API_KEY'])
        
        # SEARCH FOR A VALID MODEL
        valid_model = None
        for m in genai.list_models():
            if 'generateContent' in m.supported_generation_methods:
                if 'gemini' in m.name:
                    valid_model = m.name
                    break # Stop at the first valid Gemini model
        
        return valid_model
    except Exception as e:
        print(f"Model Search Error: {e}")
        return None

def analyze_with_gemini(transcript_text):
    if 'GEMINI_API_KEY' not in st.secrets:
        return None
    
    try:
        genai.configure(api_key=st.secrets['GEMINI_API_KEY'])
        
        # 1. FIND THE MODEL AUTOMATICALLY
        model_name = get_working_model()
        if not model_name:
            st.error("❌ Google says you have NO models available. Check your API Key permissions.")
            return None
        
        # Show the user which model we found
        print(f"--- USING MODEL: {model_name} ---")
        
        model = genai.GenerativeModel(model_name)
        
        prompt = f"""
        Act as a professional video editor.
        Read this transcript and identify the most viral, funny, or interesting 30-60 second segment.
        
        You must reply using ONLY this format:
        START: 120
        END: 180
        REASON: The joke here is very funny.

        TRANSCRIPT:
        {transcript_text[:15000]}
        """
        
        response = model.generate_content(prompt)
        text = response.text
        
        # --- FUZZY PARSING ---
        start = 0
        end = 60
        reason = "AI Selected"
        
        start_match = re.search(r'START:?\s*\*?(\d+)', text, re.IGNORECASE)
        end_match = re.search(r'END:?\s*\*?(\d+)', text, re.IGNORECASE)
        reason_match = re.search(r'REASON:?\s*(.*)', text, re.IGNORECASE)
        
        if start_match: start = float(start_match.group(1))
        if end_match: end = float(end_match.group(1))
        if reason_match: reason = reason_match.group(1)
            
        return {"start": start, "end": end, "reason": reason}

    except Exception as e:
        st.error(f"Gemini Error: {e}")
        return None

# --- FUNCTIONS ---
def download_video(url):
    timestamp = int(time.time())
    filename = f"raw_{timestamp}.mp4"
    for f in glob.glob("raw_*.mp4"): 
        try: os.remove(f) 
        except: pass

    ydl_opts = {
        'format': 'best[ext=mp4][height<=480]', 
        'outtmpl': filename,
        'writesubtitles': True,
        'writeautomaticsub': True,
        'subtitleslangs': ['en'],
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            return info.get('title', 'Unknown'), info.get('duration', 0), filename
    except Exception as e:
        return None, 0, str(e)

def clean_vtt_to_text(filename):
    vtt_files = glob.glob(filename.replace(".mp4", ".*.vtt"))
    if not vtt_files: return ""
    text = []
    try:
        with open(vtt_files[0], 'r', encoding='utf-8') as f:
            for line in f:
                if '-->' not in line and 'WEBVTT' not in line and line.strip():
                    clean = re.sub(r'<[^>]+>', '', line).strip()
                    if clean and clean not in text: text.append(clean)
        return " ".join(text)
    except: return ""

def parse_vtt_time(timestamp):
    parts = timestamp.split(':')
    return (float(parts[0]) * 3600) + (float(parts[1]) * 60) + float(parts[2])

def parse_subtitles_for_video(vtt_filename):
    segments = []
    try:
        with open(vtt_filename, 'r', encoding='utf-8') as f:
            content = f.read()
        pattern = re.compile(r'(\d{2}:\d{2}:\d{2}\.\d{3}) --> (\d{2}:\d{2}:\d{2}\.\d{3})\n(.*?)(?=\n\n|\Z)', re.DOTALL)
        matches = pattern.findall(content)
        for start_str, end_str, text in matches:
            clean_text = re.sub(r'<[^>]+>', '', text).strip().replace('\n', ' ')
            if clean_text:
                segments.append({'start': parse_vtt_time(start_str), 'end': parse_vtt_time(end_str), 'text': clean_text})
        return segments
    except:
        return []

def create_clip(input_path, start, end, mode, logo_path, captions_on):
    try:
        timestamp = int(time.time())
        output_filename = f"pro_clip_{timestamp}.mp4"
        clip = VideoFileClip(input_path).subclip(start, end)

        if mode == "Podcast (Split Screen)":
            left = clip.crop(x1=0, y1=0, x2=clip.w/2, y2=clip.h).resize(height=1920/2)
            right = clip.crop(x1=clip.w/2, y1=0, x2=clip.w, y2=clip.h).resize(height=1920/2)
            final_clip = clips_array([[left], [right]])
        else: 
            new_width = clip.h * (9/16)
            final_clip = clip.crop(x1=(clip.w/2) - (new_width/2), x2=(clip.w/2) + (new_width/2))

        if logo_path:
            logo = ImageClip(logo_path).set_duration(final_clip.duration).resize(height=150)
            logo = logo.set_position(("right", "top")).margin(right=20, top=20, opacity=0)
            final_clip = CompositeVideoClip([final_clip, logo])

        if captions_on:
            vtt_files = glob.glob(input_path.replace(".mp4", ".*.vtt"))
            if vtt_files:
                subs = parse_subtitles_for_video(vtt_files[0])
                text_clips = []
                for sub in subs:
                    s_start = sub['start'] - start
                    s_end = sub['end'] - start
                    if s_end > 0 and s_start < (end - start):
                        txt = (TextClip(sub['text'], fontsize=60, color='yellow', font='Arial-Bold', stroke_color='black', stroke_width=2, method='caption', size=(final_clip.w*0.8, None))
                               .set_position(('center', 0.75), relative=True) 
                               .set_start(max(0, s_start))
                               .set_duration(s_end - max(0, s_start)))
                        text_clips.append(txt)
                if text_clips:
                    final_clip = CompositeVideoClip([final_clip] + text_clips)

        final_clip.write_videofile(output_filename, codec='libx264', audio_codec='aac', logger=None, preset='ultrafast', threads=4)
        return output_filename
    except Exception as e:
        return f"Error: {e}"

# --- APP UI ---
st.title("⚡ ClipFlow (Auto-Healing)")

if 'video_path' not in st.session_state: st.session_state.video_path = None

with st.sidebar:
    st.header("Settings")
    mode = st.radio("Mode", ["Standard", "Podcast (Split Screen)"])
    logo = st.file_uploader("Logo", type=['png'])
    logo_path = None
    if logo:
        logo_path = "temp_logo.png"
        with open(logo_path, "wb") as f: f.write(logo.getbuffer())

url = st.text_input("Paste YouTube Link:")
if st.button("📥 Analyze Video (AI)"):
    with st.spinner("Analyzing..."):
        t, d, p = download_video(url)
        if t:
            st.session_state.video_title = t; st.session_state.duration = d; st.session_state.video_path = p
            
            transcript = clean_vtt_to_text(p)
            if transcript:
                ai_data = analyze_with_gemini(transcript)
                if ai_data and ai_data['start'] != 0:
                    st.session_state.ai_start = ai_data['start']
                    st.session_state.ai_end = ai_data['end']
                    st.session_state.ai_reason = ai_data['reason']
                    st.session_state.ai_success = True
                else:
                    st.session_state.ai_success = False
            st.rerun()

if st.session_state.video_path:
    if st.session_state.get('ai_success'):
        st.markdown(f"""<div style="background-color:#064E3B;color:#A7F3D0;padding:10px;border-radius:5px;"><h3>✅ AI Recommendation</h3><p><b>Viral Segment Found:</b> {st.session_state.ai_reason}</p></div>""", unsafe_allow_html=True)
    else:
        st.info("ℹ️ AI didn't return a confident clip. Please select manually below.")

    def_start = int(st.session_state.get('ai_start', 0))
    def_end = int(st.session_state.get('ai_end', 30))
    
    start, end = st.slider("Fine-Tune Selection", 0, int(st.session_state.duration), (def_start, def_end))
    captions = st.checkbox("Captions (YouTube Only)", value=True)
    
    if st.button("✨ Render Clip (Fast Mode)"):
        with st.spinner("Processing..."):
            out = create_clip(st.session_state.video_path, start, end, mode, logo_path, captions)
            if "Error" not in out:
                st.balloons()
                st.video(out)
                with open(out, 'rb') as f: st.download_button("Download Clip", f, "clip.mp4")
            else: st.error(out)
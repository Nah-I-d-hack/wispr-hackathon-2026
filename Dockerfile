# Bolo: one container runs the intake agent (internal :9000) and the voice app (:8000). No API keys needed to start.

# Build stage: convert the open Hindi and Bengali Whisper fine-tunes to CTranslate2 (deploy/convert_models.py).
# torch and transformers stay in this stage; only the converted models (~250 MB each) reach the final image.
FROM python:3.12-slim AS models
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.15.0 \
    && pip install --no-cache-dir transformers==5.24.1 ctranslate2==4.9.1
COPY deploy/convert_models.py /convert_models.py
RUN python /convert_models.py /models

FROM python:3.12-slim

# ffmpeg converts browser audio (webm/ogg) to 16 kHz WAV for server-side speech-to-text.
# espeak-ng is the no-key text-to-speech for phone calls (voice/tts.py); Google TTS replaces it when a key is set.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg espeak-ng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /bolo
COPY app/requirements.txt app/requirements.txt
# faster-whisper is the default speech-to-text for the phone-call screen: it runs on CPU and needs no key.
RUN pip install --no-cache-dir -r app/requirements.txt faster-whisper==1.2.1
# Bake the Whisper model into the image (~480 MB): the call screen works on first start, with no download and no
# internet. Other sizes (WHISPER_MODEL) still download on first use.
ENV HF_HOME=/opt/hf
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"
# Hindi and Bengali calls use the fine-tunes (FLEURS test WER: hi 78% -> 14%, bn 104% -> 52%; docs/SPIKE.md). English and anything
# else stay on multilingual small. Set WHISPER_MODEL_HI= / WHISPER_MODEL_BN= to an empty value to switch back.
COPY --from=models /models /opt/models
ENV WHISPER_MODEL_HI=/opt/models/whisper-hindi-small WHISPER_MODEL_BN=/opt/models/whisper-small-bn

COPY . .
# Repos already cloned on Windows may have CRLF line endings; sh would fail on them.
RUN sed -i 's/\r$//' deploy/start.sh
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["sh", "deploy/start.sh"]

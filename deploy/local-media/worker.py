"""One generation per process. All weights must already exist on local disk."""
import json
import os
from pathlib import Path
import sys
import wave


def run(request, output):
    kind, prompt = request["kind"], request["prompt"]
    if kind == "speech":
        from piper import PiperVoice
        voice_dir = Path(os.environ["MEDIA_VOICE_DIR"])
        voice = PiperVoice.load(str(voice_dir / f"en_US-{request['voice']}-medium.onnx"))
        with wave.open(str(output), "wb") as wav:
            voice.synthesize_wav(prompt, wav)
        return

    import torch
    import soundfile as sf
    torch.set_num_threads(4)
    if not torch.cuda.is_available():
        raise RuntimeError("AMD GPU unavailable; refusing an unexpectedly slow CPU generation")
    device = "cuda"
    torch.manual_seed(request["seed"])
    if kind == "image":
        from diffusers import AutoPipelineForText2Image
        pipeline = AutoPipelineForText2Image.from_pretrained(
            "stabilityai/sd-turbo", torch_dtype=torch.float16,
            revision="b261bac6fd2cf515557d5d0707481eafa0485ec2",
            variant="fp16", local_files_only=True,
        ).to(device)
        pipeline.enable_attention_slicing()
        image = pipeline(prompt=prompt, num_inference_steps=4, guidance_scale=0.0,
                         height=512, width=512,
                         generator=torch.Generator(device).manual_seed(request["seed"])).images[0]
        image.save(output)
    elif kind == "music":
        from transformers import AutoProcessor, MusicgenForConditionalGeneration
        revision = "4c8334b02c6ec4e8664a91979669a501ec497792"
        processor = AutoProcessor.from_pretrained("facebook/musicgen-small", revision=revision, local_files_only=True)
        model = MusicgenForConditionalGeneration.from_pretrained(
            "facebook/musicgen-small", revision=revision, torch_dtype=torch.float32, local_files_only=True,
        ).to(device)
        inputs = processor(text=[prompt], padding=True, return_tensors="pt").to(device)
        with torch.inference_mode():
            audio = model.generate(**inputs, do_sample=True, guidance_scale=3,
                                   max_new_tokens=request["seconds"] * 50)
        sf.write(output, audio[0, 0].float().cpu().numpy(), model.config.audio_encoder.sampling_rate)
    elif kind == "sound":
        from diffusers import AudioLDMPipeline
        pipeline = AudioLDMPipeline.from_pretrained(
            "cvssp/audioldm-s-full-v2", torch_dtype=torch.float32, local_files_only=True,
            revision="feeb3d14203495a4b6ac0893cbdedb2159b4819c",
        ).to(device)
        pipeline.enable_attention_slicing()
        audio = pipeline(prompt, num_inference_steps=25, audio_length_in_s=request["seconds"],
                         num_waveforms_per_prompt=1,
                         generator=torch.Generator(device).manual_seed(request["seed"])).audios[0]
        sf.write(output, audio, 16000)


if __name__ == "__main__":
    run(json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]))

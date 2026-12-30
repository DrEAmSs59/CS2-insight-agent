"""AI 解说配音：按片段元数据生成解说词 → OpenAI 兼容 TTS 合成 → 混入成片音轨。

模块分工：
- ``tts_client``  OpenAI 兼容 ``/audio/speech`` 客户端（VoxCPM / vLLM-Omni / OpenAI / 任意网关）
- ``script``      解说词：时长预算、落点规划、LLM 生成与模板兜底（中 / 英）
- ``mixer``       FFmpeg 混音：解说人声按落点叠加到片段音轨，并对游戏音做闪避
- ``pipeline``    合辑导出前的串联：逐片段生成带解说的临时副本
"""

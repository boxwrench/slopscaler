# Model assets

| Local filename | Bytes | SHA-256 |
|---|---:|---|
| face_landmarker.task | 3758596 | 64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff |
| pose_landmarker_full.task | 9398198 | 4eaa5eb7a98365221087693fcc286334cf0858e2eb6e15b506aa4a7ecdcec4ad |
| efficientdet_lite0.tflite | 7254339 | 4b59100025bea1235a84c1038879a6cccc9f6c49f5e41144e91e74d99e780993 |
| depth_anything_v2_small.onnx | 99060839 | afb6a5c28f3b6bf1618c6e43f02073ef9dfdc70e937502d51603e57b0a1df10c |
| whisper-base-en/config.json | 2227 | f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb |
| whisper-base-en/model.bin | 145216508 | 2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef |
| whisper-base-en/tokenizer.json | 2128466 | 929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df |
| whisper-base-en/vocabulary.txt | 422309 | ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf |

Sources:

- https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/latest/face_landmarker.task
- https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/latest/pose_landmarker_full.task
- https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float16/latest/efficientdet_lite0.tflite
- https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/4472b7362082ad9968fee890ca0f1e5aca36b93d/onnx/model.onnx (Depth Anything V2 Small, Apache-2.0)
- https://huggingface.co/Systran/faster-whisper-base.en at 3d3d5dee26484f91867d81cb899cfcf72b96be6c (Whisper base, English)

Optional, fetched by `--bodies` the first time (not by setup):

- rtmo-m.onnx, 89269977 bytes, SHA-256 750d872151ff4652f02c738efc3a547e112ce9b688fe920bc17f948e8c3afdac: `end2end.onnx` from
  https://download.openmmlab.com/mmpose/v1/projects/rtmo/onnx_sdk/rtmo-m_16xb16-600e_body7-640x640-39e78cc4_20231211.zip
  (82659451 bytes, SHA-256 6b9d3be1323cc030444f731bbe593ea61f59b9481e23da2f8b60cb4b72136e16; RTMO medium from MMPose, Apache-2.0)

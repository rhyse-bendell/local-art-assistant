"""Small files shaped like LoRAs, for testing everything except what they'd draw."""

import json
import struct

UNET = "lora_unet_input_blocks_4_1_transformer_blocks_0_attn2_to_k"


def safetensors(path, tensors: dict, metadata=None):
    """tensors: name -> shape, all zeros, half precision"""
    header, offset = {"__metadata__": metadata} if metadata else {}, 0
    for name, shape in tensors.items():
        size = 2
        for n in shape:
            size *= n
        header[name] = {"dtype": "F16", "shape": list(shape), "data_offsets": [offset, offset + size]}
        offset += size
    head = json.dumps(header).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<Q", len(head)) + head + bytes(offset))
    return path


def lora(path, context=2048, rank=4, metadata=None):
    return safetensors(path, {f"{UNET}.lora_down.weight": (rank, context), f"{UNET}.lora_up.weight": (640, rank),
                              f"{UNET}.alpha": ()}, metadata)

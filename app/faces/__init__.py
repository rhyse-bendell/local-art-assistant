"""Faces in photos: find them, keep them true in artwork, reshape them, or replace them with made-up ones.

  find.py    where the faces are, and 468 points on each (small models that come with the app; no internet, no PyTorch)
  morph.py   reshapes a face by moving those points
  synth.py   replaces a face with a made-up one, in the local ComfyUI
  keep.py    draws faces again, larger, after an AI picture, so they stay true to the photo
  store.py   faces, their masks and the changed photos ("references"), kept with the project
"""

# Optional face refinement for Windows

**Prepare → Refine face** uses a portrait to reshape the face on a static character. Its original UV coordinates, textures and body geometry are retained. Open a completed model, check the proposed portrait crop, then select **Preview face**. Switch between **Original** and **Refined** while orbiting the face. Adjust **Intensity** and select **Create copy** to save a separate model.

## Install the geometry component on the Studio host

In Windows Setup, select **TOPOS face refinement** on the **Choose the components** page. This selects the TRELLIS.2 GPU runtime that TOPOS uses. The option is available in both Desktop and Server editions. On Server, install it on the machine that processes the jobs. To continue an interrupted download, open **Repair or resume components** from the Start menu.

For a source installation with a working Studio CUDA environment, run the following command from the Studio directory.

```powershell
.\.venv\Scripts\python.exe installer\install_topos.py
```

The installer verifies existing components and downloads missing files to their canonical locations. The three geometry weights use about 3.49 GB in `models/topos`. The sources and extra Python packages live under `.tools/topos`. The environment reuses Studio’s PyTorch installation and its shared YuNet face detector. The measured footprint on an existing CUDA installation was about 3.58 GB. Downloads can be resumed by running the command again.

To verify the installed files, dependency versions and CUDA availability offline, run the following command.

```powershell
.\.venv\Scripts\python.exe installer\install_topos.py --verify-only
```

### If Google Drive reaches its download quota

When Google Drive returns a quota page for `TOPOS-DiT.model.pth`, the updated installer uses Studio's versioned GitHub mirror. **Repair or resume components** can resume an interrupted mirror download. Setup verifies the compressed archive and checks the extracted model against the original SHA-256 before installing it. [Studio model mirror](https://github.com/yoslo59/trellis-studio-models/releases/tag/topos-dit-v1)

For Windows Setup **3.16.0**, download `TOPOS-DiT.model.pth.gz` from the mirror and extract it into `models\topos` inside your Studio installation. The extracted file must be named `TOPOS-DiT.model.pth`. Its size is **2,228,761,001 bytes** and its SHA-256 is `10143fd11c43651ecd3c8109256f47b9703b5eaf9b5ae50ee28545132424730d`. Run **Repair or resume components** to verify it and finish installing TOPOS.

Allow about **4.31 GB** for the compressed archive and extracted checkpoint together, plus space for any existing partial download. The updated installer removes its temporary archive after verifying the model.

## Sources and licenses

TOPOS provides the geometry code, topology and VAE/DiT weights under its MIT license. The component uses the DINOv2 ViT-L/14 image encoder with registers under Apache 2.0. The shared YuNet detector is distributed under the license included in OpenCV Zoo. The installer pins upstream revisions, archive digests and the SHA-256 of each model file. [TOPOS license](https://github.com/ymxbj/TOPOS/blob/581ad9e218cc7559072960ea44464014c808cef3/LICENSE) · [DINOv2 license](https://github.com/facebookresearch/dinov2/blob/7764ea0f912e53c92e82eb78a2a1631e92725fc8/LICENSE) · [YuNet license](https://github.com/opencv/opencv_zoo/blob/f12e12798e8314f7c074a6656816c048dcc95b7a/models/face_detection_yunet/LICENSE).

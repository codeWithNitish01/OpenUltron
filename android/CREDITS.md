# Credits

Pilot on Android (`PilotService.kt`) builds on ideas and code from
[OpenPhoneUse](https://github.com/joungminsung/OpenPhoneUse) by joungminsung, under this licence:

```
MIT License

Copyright (c) 2026 joungminsung

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

The instant commands (`CommandPlugin.kt`, `frontend/src/lib/commands.ts`) are adapted from
[Vikas Kashyap](https://github.com/vikas-kashyap97)'s Ultron phone app, contributed in #83.

"Hey Ultron" on Android (`WakeService.kt`) uses, both under the
[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0):

- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 2.0.2 by the k2-fsa project, unchanged, inside the app.
  It includes [ONNX Runtime](https://github.com/microsoft/onnxruntime) by Microsoft (MIT License).
- [sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01](https://www.modelscope.cn/models/pkufool/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01)
  by pkufool, the voice model. The app downloads it, unchanged, when you switch "Hey Ultron" on.

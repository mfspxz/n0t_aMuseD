# Third-party licenses

This project is released into the public domain under the Unlicense (see
LICENSE). It is a hardened fork of the MIT-licensed project
[tayaee/muse-drive](https://github.com/tayaee/muse-drive); portions of the
original source remain under the MIT License, reproduced below.

## tayaee/muse-drive (upstream)

MIT License

Copyright (c) 2025 tayaee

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

## Runtime dependencies

Installed as Python packages (their licenses are not bundled in this file):

| Package | License |
| --- | --- |
| WsgiDAV, cheroot | MIT |
| curl_cffi (libcurl) | MIT / curl license |
| cryptography (via noiseprotocol) | Apache-2.0 / BSD |
| protobuf | BSD-3-Clause |
| rclone (optional, separate binary) | MIT |

Standalone builds bundle these dependencies; their license files are included
by the build tooling where applicable.

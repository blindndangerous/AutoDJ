# Install AutoDJ

This guide installs AutoDJ on Windows, Linux or macOS, or in Docker on a server or NAS. It then
shows how to open AutoDJ from other devices on your network.

## Choose how to install

- **Windows**: the easiest way. One command installs everything AutoDJ needs.
- **Linux or macOS**: the same launcher; you install two tools first. On macOS, analysis always
  runs on the processor, not the graphics card.
- **Docker**: for a home server or NAS that runs containers. Analysis runs on the processor.

For a small host that needs browser playback or streaming without local music-model
analysis, choose [no-model setup](../setup.md#no-model-installation). Clone using the
platform steps below, then run that explicit setup before the first launcher start.
It omits model packages, model downloads and sound-card output packages. Guided
default setup and the container remain model-capable.

Whichever you choose, AutoDJ runs on your own computer and processes your music locally by default. If you configure a remote analysis worker, that worker receives the songs it analyses; see [Using a GPU machine](../operations.md#using-a-gpu-machine).

## What you need

- A computer that stays on while the station plays, with music it can read.
- An internet connection and disk space for setup. Standard model-capable setup and
  analysis downloads need several gigabytes; no-model setup reduces dependencies but
  still needs space for Python, audio packages, music and saved station data.
- An optional NVIDIA or recent AMD graphics card for faster analysis.

## Windows

1. Install [Git for Windows](https://git-scm.com/downloads).
2. Open PowerShell in the folder where you want AutoDJ, and run:

   ```powershell
   git clone https://github.com/blindndangerous/AutoDJ
   cd AutoDJ
   .\autodj.cmd
   ```

3. The first time, AutoDJ checks for two tools: uv, which installs Python and AutoDJ's packages,
   and FFmpeg, which plays MP3 and M4A files and makes the stream. If either is missing, it asks:
   "Download and install ... for your Windows account with WinGet? [y/N]". Type `y` and press
   Enter. The default answer is No.
4. Guided setup starts. See [First start](#first-start).

Later, start AutoDJ with the same command, `.\autodj.cmd`. Use it for every other command too,
such as `.\autodj.cmd doctor`. You never need to activate anything first.

## Linux and macOS

1. Install [Git](https://git-scm.com/downloads), [uv](https://docs.astral.sh/uv/getting-started/installation/)
   and [FFmpeg](https://ffmpeg.org/download.html). Most Linux systems have Git and FFmpeg in
   their package manager.
2. In a terminal, run:

   ```bash
   git clone https://github.com/blindndangerous/AutoDJ
   cd AutoDJ
   ./autodj
   ```

3. Guided setup starts. See [First start](#first-start).

Later, start AutoDJ with `./autodj`, and use it for every other command, such as
`./autodj doctor`.

## First start

The first start runs guided setup:

1. Detects your processor and graphics card, then recommends CPU, NVIDIA, or AMD.
2. Asks for a web port, `Local web port [8080]:`. Press Enter to keep 8080 unless another
   program uses it.
3. Shows the plan and asks `Apply this setup plan? (y/n) [n]:`. Type `y`.
4. Installs Python and packages, then checks analysis.
5. Offers to import three test tracks. You can answer No.

When setup finishes, AutoDJ starts. It prints the address of its web page, normally
  `http://localhost:8080`. Open the exact address printed in your terminal. AutoDJ does not
open a browser by itself unless you start it with `--open`.

To install without starting AutoDJ, run `.\autodj.cmd setup` on Windows or `./autodj setup`
elsewhere. [Set up AutoDJ](../setup.md) explains setup options.

Your library starts empty. Next, [add your music](add-your-music.md).

### Graphics cards

Setup picks a supported graphics card automatically. [AMD GPU support](../windows-amd.md)
lists Windows AMD cards. Otherwise analysis uses the processor. A graphics card speeds up
song analysis, not playback.

## Docker and NAS

AutoDJ ships a `compose.yaml` file for Docker Compose. It runs the ready-built image AutoDJ
publishes on GitHub Container Registry, so nothing is built on the server. In Docker, AutoDJ runs
in LAN mode: other devices on your network can open it, and each browser pairs once with a code.

1. On the server, clone AutoDJ to get `compose.yaml`, then switch to the release you will run.
   The default image is the newest release, so use the newest tag on the
   [releases page](https://github.com/blindndangerous/AutoDJ/releases) in place of `vX.Y.Z`:

   ```bash
   git clone https://github.com/blindndangerous/AutoDJ
   cd AutoDJ
   git switch --detach vX.Y.Z
   ```

   This keeps `compose.yaml` and the example settings matched to the image. Stay on `master`
   only if you choose the development image.

2. Create a file named `.env` beside `compose.yaml`, with your own paths:

   ```dotenv
   AUTODJ_MUSIC_DIR=/volume1/music
   AUTODJ_INDEX_DIR=./index
   AUTODJ_MODEL_DIR=./models
   AUTODJ_UID=1000
   AUTODJ_GID=1000
   ```

   - `AUTODJ_MUSIC_DIR` is your music folder. Inside the container it is `/music`.
   - `AUTODJ_INDEX_DIR` is where AutoDJ keeps its library, settings and logs.
   - `AUTODJ_MODEL_DIR` is where the analysis model is downloaded.
   - `AUTODJ_UID` and `AUTODJ_GID` are the user and group that own those folders. Find them with
     `id -u` and `id -g`. Without them, the container runs as user 10001, which may not be
     allowed to write your folders.

3. Create the folders, download the image and start AutoDJ:

   ```bash
   mkdir -p index models
   docker compose pull
   docker compose up -d
   ```

4. Find the address and get a pairing code:

   ```bash
   docker compose logs autodj
   docker compose exec autodj autodj devices pairing-code
   ```

   The log shows the addresses to open, such as `http://radio.example.com:8080`. It never shows a
   pairing code, because the log is kept; the second command prints an 8-digit code.
5. Open one of the addresses in a browser and type the code.
6. In **Library tools**, add the folder `/music`.

The container restarts after a crash or reboot. Its addresses are the server's addresses.

Some things to know:

- The default image is the newest release. To follow development, stay on one release, or build
  the image yourself (for example on an ARM computer), see
  [Choose an image](operations/containers-and-windows.md#choose-an-image).
- Shared server settings, such as HTTPS certificates, go in `config.toml` or
  `config.local.toml` beside `compose.yaml`. Give paths inside that folder as relative paths,
  such as `ssl_certfile = "certs/fullchain.pem"`. Restart with `docker compose restart autodj` after a change.
  Set a station's **Playback output** in **Settings**, **Station**, **General**.
- The image includes FFmpeg, and its analysis runs on the processor. On a computer with an
  NVIDIA graphics card, the `-cuda` image can analyse on the card instead; see
  [Use an NVIDIA GPU](operations/containers-and-windows.md#use-an-nvidia-gpu).
- The music folder is mounted read-only, so AutoDJ cannot write tag edits into your files.
- To use a [beets](https://beets.io/) library, set `AUTODJ_BEETS_PATH` to the folder that holds
  beets' `library.db`, and set `beets_db = "/beets/library.db"` in the `[library]` section of
  `config.local.toml`. Beets' stored music paths must match the folder AutoDJ sees, `/music`
  in the default Docker mount. For relative paths, set `music_dir = "/music"` as the Beets base.
  This does not register music: add `/music` in Library. Categories and clock conditions can
  infer a missing base in limited cases; see [Beets paths](operations/categories.md#beets-paths-and-music_dir).
- Stereo Tool is not in the image. Download it from Settings, Global, Server; it is saved in the index
  folder.
- To get a new pairing code later, run
  `docker compose exec autodj autodj devices pairing-code`.

### A NAS without a graphics card

For faster analysis, create a token in **Settings**, **Global**, **Analysis workers** and run
`autodj worker` on a GPU computer. See [Using a GPU machine](../operations.md#using-a-gpu-machine).

## Use AutoDJ from other devices

By default, AutoDJ answers only on the computer it runs on. To open it from a phone, tablet or
another computer on your network, start it in LAN mode:

- Windows: `.\autodj.cmd serve --lan`
- Linux and macOS: `./autodj serve --lan`

AutoDJ prints its network addresses. While no browser is paired, it also prints an 8-digit pairing
code in the terminal. When its output goes to a log or a service manager instead, it prints how to
get a code: run `autodj devices pairing-code`.

1. On the other device, open one of the addresses.
2. Type the pairing code. That browser stays paired; it does not need the code again.
3. For the next device, get a new code: run `autodj devices pairing-code`, or press **Show
   pairing code** in Settings, **Global**, **Server** on a browser that is already paired.

Each code pairs one device and changes every five minutes. To keep LAN mode on, add this to
`config.toml` and restart AutoDJ:

```toml
[server]
lan = true
```

In **Browser access** in **Settings**, **Global**, **Server**, each row's **Options for <device name>** menu has **Rename** and **Revoke access**. Use **Sign out this browser** to end the current browser's session.

If another device cannot connect, check the firewall on the AutoDJ computer. Windows may show a
Windows Security prompt the first time; allow access on private networks. On Linux, open the
port, for example `sudo ufw allow 8080/tcp`.

Listeners do not pair. Anyone who can reach the address can listen to the stream; see
[Streaming and relays](streaming-and-relays.md).

### HTTPS

HTTPS protects pairing codes and enables gate stutter, bitcrusher, freeze, and glitch in remote browsers.

To use HTTPS, give AutoDJ a certificate and its private key in `config.toml`:

```toml
[server]
ssl_certfile = "certs/radio.pem"
ssl_keyfile = "certs/radio-key.pem"
```

Every device must trust the certificate. [HTTPS on your home network](../operations.md#https-on-your-home-network)
shows how to make one.

## Move an existing station to a new computer

Install AutoDJ fresh on the new computer, then restore a backup from the old one. Do not copy the
`.uv` folder between computers. [Moving an existing station](../setup.md#moving-an-existing-station)
has the steps.

## Update AutoDJ

A source checkout started with `./autodj serve` or `.\autodj.cmd serve` updates from
**Settings**, **Global**, **Update and restart** with **Update AutoDJ**, which makes the backup itself; see
[Update from the page](backups-and-updates.md#update-from-the-page). Otherwise back up first with
`autodj backup` and follow [Back up and update AutoDJ](backups-and-updates.md) for source, wheel,
and Docker updates.

## Release artifacts

Each tagged release publishes a wheel, source archive, CycloneDX SBOM, and a cosign signature
bundle for each artifact. The wheel includes the web page. AutoDJ is not on PyPI. Choose a version
on the [AutoDJ releases page](https://github.com/blindndangerous/AutoDJ/releases), then replace
both `X.Y.Z` values to install the wheel:

```bash
uv pip install "autodj[all] @ https://github.com/blindndangerous/AutoDJ/releases/download/vX.Y.Z/autodj-X.Y.Z-py3-none-any.whl"
```

The wheel resolves dependencies from PyPI. It does not run the launcher's hardware-aware setup.
To verify a downloaded artifact and its `.bundle` with cosign, use the release workflow's GitHub
Actions identity and issuer. See [Sigstore blob verification](https://docs.sigstore.dev/cosign/verifying/verify/):

```bash
cosign verify-blob autodj-X.Y.Z-py3-none-any.whl --bundle autodj-X.Y.Z-py3-none-any.whl.bundle --certificate-identity https://github.com/blindndangerous/AutoDJ/.github/workflows/release.yml@refs/tags/vX.Y.Z --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

The SBOM lists components from the release checkout. Keep it with the artifact for auditing.

## Uninstall

Stop AutoDJ and make a backup if you want to keep station settings. For a source checkout,
remove the checkout and its `.venv` after saving any music, `index`, `models`, configuration,
and recordings you need. A model cache may also remain in `~/.cache/huggingface` or `HF_HOME`.
For a wheel, run `uv pip uninstall autodj` in the environment that holds it.

For Docker, `docker compose down --volumes` removes containers and Compose named volumes;
bind-mounted music, index, and model folders remain on the host. Remove the image with
`docker image rm ghcr.io/blindndangerous/autodj:stable`, or the tag you chose, or
`docker image rm autodj:local` if you built it yourself. See [Back up and update AutoDJ](backups-and-updates.md)
for what a backup keeps.

## Related pages

- [Add your music](add-your-music.md)
- [Troubleshooting](troubleshooting.md#installing-and-starting)
- [Settings reference: Server](../settings-reference.md#server)

AutoDJ and this page were developed with AI assistance.

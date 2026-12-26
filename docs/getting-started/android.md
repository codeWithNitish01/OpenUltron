# Set up Ultron on Android

You need a phone with Android 7 or newer and a few minutes. You don't need a PC, and there is a free way to run everything.

Ultron for Android is a test version and isn't in the Play Store yet.

## 1. Install the app

1. On your phone, open the [releases page](https://github.com/codeWithNitish01/OpenUltron/releases) and find the newest **Android** release.
2. Under **Assets**, tap the file that ends in `arm64.apk`. It's about 37 MB.
3. Open the downloaded file. Android asks whether your browser may install apps: allow it, go back and tap **Install**.

Download Ultron only from that page.

## 2. Choose how Ultron thinks

On the first start, Ultron asks "How should I think?". Pick one. You can add the others later in **Settings > AI and keys**.

| Choice | Good for | What you need |
|---|---|---|
| **AI key** | Most people | A free account at OpenRouter, NVIDIA or Google |
| **On this phone** | Privacy, no internet | A 2.5 GB download on Wi-Fi, and best 6 GB of memory or more |
| **Link my PC** | You already use Ultron on your PC | Ultron and Tailscale on your PC: [how to link](https://github.com/codeWithNitish01/OpenUltron/blob/main/android/README.md#link-your-pc-once) |

### Get a free AI key

1. Tap **AI key**, then **OpenRouter**, **NVIDIA** or **Google**.
2. Tap the **Open** button and sign in on the page that opens.
3. Create a key, give it any name and copy it.
4. Go back to Ultron and tap **Paste my key**. Ultron tries the key before it saves it.

Add a second free key if you can: Ultron uses it when the first AI is busy. Never show your key in a video or post it anywhere.

Claude and OpenAI cost money. Ultron uses them only after you switch them on.

## 3. Say something

Tap the orb, allow the microphone and try one of these:

- "Will it rain tomorrow?"
- "Set a timer for 10 minutes."
- "Turn on the flashlight."

You can also type. The camera button is on the left.

## 4. Switch on Pilot (optional)

Pilot taps and types in other apps for you. It needs Android 11 or newer.

1. Tap the crosshair, then **Open Android settings**.
2. Open **Ultron Pilot** and switch it on. On some phones it's under "Installed apps" or "Downloaded apps".
3. Go back to Ultron, tap the crosshair again and then **Start Pilot**.
4. Say "Open Clock and set an alarm for 7."

**Is the switch grey, or does Android say "Restricted setting"?** Open your phone's Settings > Apps > Ultron, tap the three dots at the top right and choose **Allow restricted settings**. Then try step 2 again.

Pilot asks before it sends, buys or deletes something, and **STOP** ends it at once. It can still tap the wrong thing, so watch it work.

## Update

Open **Settings > About and help** in Ultron and tap **Check for updates**. Your settings and keys stay.

## If something doesn't work

| Problem | Try this |
|---|---|
| "App not installed" | Check that you have the `arm64` file and enough free space. Very old phones can't run it. |
| Ultron doesn't hear you | Allow the microphone: phone Settings > Apps > Ultron > Permissions. |
| Your key isn't accepted | Create a new one and copy all of it. |
| The AI is busy or you reached its limit | Wait a moment, or add a second free key. |
| Something else | In Ultron: **Settings > About and help > Report a problem**. It opens a public GitHub page, so leave your keys out. |

More about routines, teaching Ultron a task, and security: [Open Ultron for Android](https://github.com/codeWithNitish01/OpenUltron/blob/main/android/README.md).

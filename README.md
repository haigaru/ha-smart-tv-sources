# Smart TV Sources

Adds TV channels and apps to the source list of a TV in Home Assistant. Pick a channel or YouTube right in the TV tile, including in the iPhone Home app.

**🇻🇳 Tiếng Việt:** Thêm kênh truyền hình và app vào danh sách nguồn (source) của TV trong Home Assistant. Chọn VTV1 hay YouTube ngay trong ô TV, kể cả trên app Nhà của iPhone. → **[Xem hướng dẫn đầy đủ bằng tiếng Việt](README.vi.md)**

> **About this project:** I am a hobbyist and I don't know how to code. The ideas come from needs in my own home, and all of the code was written by [Claude](https://claude.ai) (Anthropic's AI). Please keep that in mind when you use it. Bug reports, suggestions and code fixes are very welcome.

> **Beta:** passes its automated tests but has not yet had long-term use with a real TV.

## Features

- Creates a virtual TV; power, volume and playback go straight to the real one
- Add **channels** by number, by key names, or from the list found on the TV
- Add **apps** by app ID or from the list found on the TV
- Works while the TV is off: turns it on, waits, then opens the channel
- Picking another source or turning the TV off cancels the one in progress
- Keeps the TV's own HDMI inputs
- Supports **regular, non-smart TVs** with a power-metering plug and a Broadlink
- The iPhone Home app lists sources in the order you entered them

Finding channels and apps works with Sony TVs (Sony Bravia TV integration). Other TVs work with typed entries if their integration can open apps with `play_media`.

## Screenshots

<table>
<tr><th>Step 1: select the TV</th><th>Step 2: channels and apps</th></tr>
<tr>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-tv-sources/main/images/setup-1-tv.png" alt="Step 1: select the TV" width="320"></td>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-tv-sources/main/images/setup-2-sources.png" alt="Step 2: channels and apps" width="320"></td>
</tr>
</table>

## Requirements

Home Assistant 2026.10 or later and a TV that already has a `media_player` entity. Channels tuned with number keys also need a `remote` entity.

## Installation

**HACS:** ⋮ → Custom repositories → add `https://github.com/haigaru/ha-smart-tv-sources` as an **Integration** → download → restart Home Assistant.

**Manual:** copy `custom_components/smart_tv_sources` into the `custom_components` folder of Home Assistant and restart.

Turn the TV on, then go to **Settings → Devices & services → Add integration → Smart TV Sources**.

## List format

One entry per line, `Name = value`:

```
VTV1 = 1
VTV12 = 12
```

The number is the channel number in your live TV app. By default **TiviMate** on a Sony TV is opened before the number is sent; change the app ID under **Advanced** if you use another app.

Once the live TV app has been opened through the virtual TV, only the number is sent. TVs do not report the open app, so if you switched to another app with the TV remote, pick the live TV app from the list once.

## Regular (non-smart) TV

For a TV that is switched with an infrared remote and has an Android box connected, without HDMI-CEC. You need a **power-metering plug** for the TV and a **Broadlink** that can see it.

1. Plug only the TV into the metering plug. The plug is only read, never switched off.
2. Select the Android box as the real TV, then open the **Regular TV** section.
3. Select the power sensor and the Broadlink, turn on **Learn the power button** and submit, then press the power button on the TV remote.

The TV and the box then turn on and off together, whichever remote is used. The code is sent only when the two differ, so the TV does not end up reversed, and it is sent once more if the power does not change.

- Choose a plug that reports changes within a few seconds, and set the wait longer than that.
- Turning the box on from the TV only works if Home Assistant can still reach the box while it sleeps. Some boxes drop off the network. For those, turn on **Turn off only the TV, keep the box running**: the box is then only paused when you switch off with the TV remote or from Home Assistant.
- Check the power the TV uses in standby, which can be close to 20 W, and set the threshold well above it.

## HomeKit

Expose the virtual TV instead of the real one, in `accessory` mode. HomeKit accepts about 90 sources. If the Home app does not pick up a changed list, remove the TV from the Home app and add it again.

## Limitations

Most TVs do not report which app or channel is open. If you change channels with the TV remote, the virtual TV keeps showing the last one you picked.

If the TV also has a Google Cast entity in Home Assistant, select it in the options. Apps that support Cast, such as YouTube, are then shown even when opened with the remote, and number keys are sent only after the previous app has closed. Cast cannot tell which channel the live TV app is on.

# Using SELFMAX on iPhone

## Home Screen app (main way to log)

Open the SELFMAX URL in Safari, tap **Share → Add to Home Screen**, then open it from the Home Screen and sign in with the access token once. It opens full-screen like an app. It keeps its own sign-in, separate from Safari, for 30 days.

To log a workout:

1. Tap what you trained. Your splits (Chest + Triceps, Back + Biceps, Shoulders + Legs, plus any other combination you have logged) are one tap each. **Other** lets you pick body parts freely, for a day like Back + Biceps + Core.
2. The log fills in with the plan for that group: your last exercises at their next weights, topped up for balance, with the reps left for you to enter. Change anything and tap **Log workout**. The **Today's plan** card above suggests the day's group (shifted along after a missed day); **Start this workout** fills the log in from it.

The log format is one exercise per line:

```text
Bench press: 60x8x3, 65x6
Dips: 0x12x3
```

Each set is `WEIGHTxREPS` in kilograms. Add `xSETS` to repeat a set: `60x8x3` is three sets of 8 at 60 kg. `0` kg is bodyweight. On an assisted machine the weight is the assistance. Cardio is minutes and km (`Treadmill: 20 min, 2 km`), or segments as you change speed and incline: `Treadmill: 5 min @ 5 km/h 0%, 20 min @ 5 km/h 12%`.

To log a meal, type or dictate it with the keyboard's microphone ("2 rotis, dal and a bowl of curd") and tap **Estimate**. Gemini splits it into items with portions, calories and macros; nothing is saved until you check them, correct anything that is off, and tap **Save meal**. Or tap **Photo** to take or choose a picture of the plate; anything typed in the box is sent with it as a note ("ate half", "cooked in ghee"). The photo is shrunk on the phone, re-encoded on the server without location or other metadata, sent to Gemini once, and never saved. If estimates are unavailable or today's limit is reached, use **Enter by hand**.

## Log workout Shortcut (optional, for Siri)

The same flow as a Shortcut. It offers the splits you have already logged; log a new combination once in the Home Screen app first.

1. **Get Contents of URL**: `<SELFMAX URL>/v1/body/splits`, Method `GET`, Headers `Authorization` = `Bearer <access token>`.
2. **Get Dictionary Value**: *All Keys* in *Contents of URL*.
3. **Choose from List**: *Dictionary Value*, prompt `What did you train?`
4. **Get Dictionary Value**: *Value* for *Chosen Item* in *Contents of URL*. This is the split.
5. **Get Dictionary Value**: *Value* for `log` in the split.
6. **Ask for Input**: Input Type *Text*, prompt `Workout`, *Allow Multiple Lines* on, Default Answer = the `log` value.
7. **Format Date**: Date *Current Date*, Date Format *Custom*, format string `yyyy-MM-dd`.
8. **Get Contents of URL**:
   - URL: `<SELFMAX URL>/v1/body/workouts`
   - Method: `POST`
   - Headers: `Authorization` = `Bearer <access token>`
   - Request Body: *JSON*, with three fields:
     - `performed_on` = *Formatted Date*
     - `body_parts` = the split's `body_parts` value
     - `log` = *Provided Input*
9. **Show Result**: *Contents of URL*. If a line has a mistake, the result names it, for example `Line 2: write each line as ...`.

The access token is stored inside the Shortcut. Do not share the Shortcut, since sharing copies its header values. If it leaks, rotate the token (see [DEPLOY.md](DEPLOY.md#access-token)) and update the Shortcut.

A mistaken entry can be deleted from the dashboard's history.

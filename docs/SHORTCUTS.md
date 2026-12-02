# iPhone Shortcuts

## Log workout

Logs a workout in the same plain-text format as the dashboard:

```text
Bench press: 60x8x3, 65x6
Pull-up: 0x10x3
```

One exercise per line. Each set is `WEIGHTxREPS` in kilograms; add `xSETS` to repeat a set (`60x8x3` is three sets of 8 at 60 kg). `0` kg is bodyweight.

Build it in the Shortcuts app with four actions:

1. **Ask for Input**: Input Type *Text*, prompt `Workout`, *Allow Multiple Lines* on.
2. **Format Date**: Date *Current Date*, Date Format *Custom*, format string `yyyy-MM-dd`. The API takes a plain date; the default date format is rejected.
3. **Get Contents of URL**:
   - URL: `<SELFMAX URL>/v1/body/workouts`
   - Method: `POST`
   - Headers: `Authorization` = `Bearer <access token>`
   - Request Body: *JSON*, with `performed_on` = *Formatted Date* and `log` = *Provided Input*
4. **Show Result**: *Contents of URL*. A saved workout comes back as the stored record; a mistake comes back with a `message` naming the line, for example `Line 2: write each line as ...`.

The access token is stored inside the Shortcut. Do not share the Shortcut, since sharing copies its header values. If it leaks, rotate the token (see [DEPLOY.md](DEPLOY.md#access-token)) and update the Shortcut.

A mistaken entry can be deleted from the dashboard's history.

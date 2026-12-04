let vinkel = 0
let gaatt = 0
let timer = 0
let aktiv = false
let pauset = false
let start = 0
let brukt = 0
let pauseStart = 0
let total = 0
let status = "venter"   // venter, henter, aktiv, pause, nullstilt, ferdig
let venterPaaPi = false
let ventStart = 0
let nullstiltTid = 0     // når "Nullstilt" ble vist
let xVises = false       // om X-en vises på LED-ene
let xTid = 0             // når X-en ble vist
let VIS_TID = 5000       // hvor lenge X og "Nullstilt" vises (ms)

// TEST: 10000 (1 "time" = 10 sek). Ekte: 3600000
let msPerTime = 10000
let pauseGrense = 30000
let standardTimer = 8   // brukes hvis Pi-en ikke svarer

// ---- SERVO-INNSTILLINGER ----
// Hvis servoen surrer i en ende, når den ikke helt dit: flytt tallet litt inn
let SERVO_MIN = 0
let SERVO_MAX = 170

music.setBuiltInSpeakerEnabled(false)
serial.redirectToUSB()
serial.setBaudRate(BaudRate.BaudRate115200)
pins.servoWritePin(AnalogPin.P1, SERVO_MIN)
OLED12864_I2C.init(60)
OLED12864_I2C.zoom(true)

function toSiffer(n: number): string {
    return n < 10 ? "0" + n : "" + n
}

// ms -> "t:mm:ss" (omregnet til ekte timer, også i testmodus)
function formaterTid(ms: number): string {
    let sek = Math.floor(ms * (3600000 / msPerTime) / 1000)
    let t = Math.floor(sek / 3600)
    let m = Math.floor((sek % 3600) / 60)
    let s = sek % 60
    return t + ":" + toSiffer(m) + ":" + toSiffer(s)
}

function startKlokke(timer: number) {
    total = timer * msPerTime
    venterPaaPi = false
    brukt = 0
    start = control.millis()
    pauset = false
    aktiv = true
    status = "aktiv"
    pins.servoWritePin(AnalogPin.P1, SERVO_MIN)
}

function telefonNed() {
    if (status == "ferdig") {
        // Ferdig: telefonen må tas opp (nullstilles) før en ny runde kan starte
        return
    }
    if (pauset) {
        pauset = false
        start = control.millis()
        aktiv = true
        status = "aktiv"
        serial.writeLine("PHONE_BACK")
    } else if (!(aktiv)) {
        serial.writeLine("PHONE_ON")
        venterPaaPi = true
        ventStart = control.millis()
        status = "henter"
    }
}

function telefonOpp() {
    if (aktiv) {
        aktiv = false
        pauset = true
        status = "pause"
        brukt += control.millis() - start
        pauseStart = control.millis()
        serial.writeLine("PHONE_OFF")
    } else if (venterPaaPi) {
        venterPaaPi = false
        status = "venter"
    } else if (status == "ferdig") {
        // Telefonen tatt opp etter at tiden er ute: nullstill skiven
        brukt = 0
        status = "venter"
        pins.servoWritePin(AnalogPin.P1, SERVO_MIN)
    }
}

// ---- Radio (settes opp én gang, ikke inne i forever) ----
radio.setGroup(1)

radio.onReceivedString(function (msg) {
    if (msg == "down") {
        xVises = false
        basic.showIcon(IconNames.Yes)      // button pressed
        telefonNed()
    } else if (msg == "up") {
        basic.showIcon(IconNames.No)       // button released
        xVises = true
        xTid = control.millis()
        telefonOpp()
    }
})

radio.onReceivedNumber(function (seconds) {
    basic.pause(500)
    basic.showString("" + seconds)
})

// Svar fra Pi-en: antall timer
serial.onDataReceived(serial.delimiters(Delimiters.NewLine), function () {
    timer = parseFloat(serial.readUntil(serial.delimiters(Delimiters.NewLine)))
    if (timer > 0) {
        startKlokke(timer)
    }
})

// Skiven
basic.forever(function () {
    if (aktiv) {
        gaatt = brukt + (control.millis() - start)
        vinkel = SERVO_MIN + Math.round(Math.min(1, gaatt / total) * (SERVO_MAX - SERVO_MIN))
        pins.servoWritePin(AnalogPin.P1, vinkel)
        if (gaatt >= total) {
            aktiv = false
            status = "ferdig"
            // Slipp servoen så den ikke står og presser mot enden
            pins.digitalWritePin(DigitalPin.P1, 0)
            serial.writeLine("DONE")
            radio.sendString("FERDIG")
        }
    }
    if (pauset && control.millis() - pauseStart >= pauseGrense) {
        pauset = false
        brukt = 0
        status = "nullstilt"
        nullstiltTid = control.millis()
        pins.servoWritePin(AnalogPin.P1, SERVO_MIN)
        serial.writeLine("RESET")
        radio.sendString("NULLSTILT")
    }
    // "Nullstilt" vises bare i 5 sek, så tilbake til "Legg ned telefonen"
    if (status == "nullstilt" && control.millis() - nullstiltTid >= VIS_TID) {
        status = "venter"
    }
    // X-en på LED-ene forsvinner etter 5 sek
    if (xVises && control.millis() - xTid >= VIS_TID) {
        xVises = false
        basic.clearScreen()
    }
    // Ingen svar fra Pi-en innen 3 sek: start med standardtid
    if (venterPaaPi && control.millis() - ventStart > 3000) {
        startKlokke(standardTimer)
    }
    basic.pause(200)
})

// OLED-skjermen (stor tekst, oppdateres hvert sekund)
basic.forever(function () {
    OLED12864_I2C.clear()
    if (status == "aktiv") {
        OLED12864_I2C.showString(0, 0, "Igjen:", 1)
        OLED12864_I2C.showString(0, 2, formaterTid(total - gaatt), 1)
    } else if (status == "pause") {
        let igjen = Math.max(0, Math.ceil((pauseGrense - (control.millis() - pauseStart)) / 1000))
        OLED12864_I2C.showString(0, 0, "Pause!", 1)
        OLED12864_I2C.showString(0, 1, "Tilbake", 1)
        OLED12864_I2C.showString(0, 2, "innen " + igjen + "s", 1)
    } else if (status == "nullstilt") {
        OLED12864_I2C.showString(0, 1, "Nullstilt", 1)
    } else if (status == "ferdig") {
        OLED12864_I2C.showString(0, 1, "Godt sovet!", 1)
    } else if (status == "henter") {
        OLED12864_I2C.showString(0, 1, "Henter tid", 1)
    } else {
        OLED12864_I2C.showString(0, 1, "Legg ned", 1)
        OLED12864_I2C.showString(0, 2, "telefonen", 1)
    }
    basic.pause(1000)
})

// ---- MIDLERTIDIG TEST ----
input.onButtonPressed(Button.A, function () {
    if (pauset) {
        telefonNed()
    } else if (!(aktiv)) {
        startKlokke(standardTimer)
    }
})
input.onButtonPressed(Button.B, function () {
    telefonOpp()
})

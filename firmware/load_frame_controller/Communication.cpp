#include <Arduino.h>

#include "Communication.h"
#include "Config.h"
#include "MotorController.h"


/*
 * ============================================================
 * STEP COMMAND
 * ============================================================
 *
 * Format:
 *
 * STEP,<axis>,<steps>,<direction>
 *
 * Examples:
 *
 * STEP,1,2000,FWD
 * STEP,1,2000,REV
 * STEP,2,500,FWD
 * STEP,2,500,REV
 *
 * Motion is scheduled through startMotion() and is therefore
 * non-blocking.
 */

static void processStepCommand(
    const String &command
)
{
    /*
     * Locate separators.
     */

    int comma1 =
        command.indexOf(',');

    int comma2 =
        command.indexOf(
            ',',
            comma1 + 1
        );

    int comma3 =
        command.indexOf(
            ',',
            comma2 + 1
        );


    if (
        comma1 < 0 ||
        comma2 < 0 ||
        comma3 < 0
    )
    {
        Serial.println(
            "ERROR:STEP_FORMAT"
        );

        return;
    }


    /*
     * Extract fields.
     */

    String axisString =
        command.substring(
            comma1 + 1,
            comma2
        );


    String stepsString =
        command.substring(
            comma2 + 1,
            comma3
        );


    String directionString =
        command.substring(
            comma3 + 1
        );


    axisString.trim();

    stepsString.trim();

    directionString.trim();

    directionString.toUpperCase();


    /*
     * Validate axis.
     */

    int axis =
        axisString.toInt();


    if (
        axis != 1 &&
        axis != 2
    )
    {
        Serial.println(
            "ERROR:INVALID_AXIS"
        );

        return;
    }


    /*
     * Validate step count.
     */

    long requestedSteps =
        stepsString.toInt();


    if (
        requestedSteps <= 0
    )
    {
        Serial.println(
            "ERROR:INVALID_STEPS"
        );

        return;
    }


    if (
        static_cast<unsigned long>(
            requestedSteps
        )
        >
        MAX_MANUAL_STEPS
    )
    {
        Serial.println(
            "ERROR:STEP_LIMIT"
        );

        return;
    }


    /*
     * Validate direction.
     */

    bool forward;


    if (
        directionString ==
        "FWD"
    )
    {
        forward = true;
    }

    else if (
        directionString ==
        "REV"
    )
    {
        forward = false;
    }

    else
    {
        Serial.println(
            "ERROR:INVALID_DIRECTION"
        );

        return;
    }


    /*
     * Drivers must already be enabled.
     */

    if (!motorsEnabled())
    {
        Serial.println(
            "ERROR:MOTORS_DISABLED"
        );

        return;
    }


    /*
     * Do not overwrite an active movement on this axis.
     */

    if (
        axisMotionActive(
            static_cast<uint8_t>(
                axis
            )
        )
    )
    {
        Serial.println(
            "ERROR:AXIS_BUSY"
        );

        return;
    }


    /*
     * Schedule non-blocking motion.
     */

    bool success =
        startMotion(
            static_cast<uint8_t>(
                axis
            ),
            static_cast<unsigned long>(
                requestedSteps
            ),
            forward
        );


    if (!success)
    {
        Serial.println(
            "ERROR:STEP_FAILED"
        );

        return;
    }


    /*
     * Confirmation.
     */

    Serial.print(
        "OK:STEP,AXIS="
    );


    Serial.print(
        axis
    );


    Serial.print(
        ",STEPS="
    );


    Serial.print(
        requestedSteps
    );


    Serial.print(
        ",DIR="
    );


    Serial.print(
        forward
            ? "FWD"
            : "REV"
    );


    Serial.print(
        ",SPS="
    );


    Serial.println(
        getMotorStepFrequency(
            static_cast<uint8_t>(
                axis
            )
        )
    );
}


/*
 * ============================================================
 * SPEED COMMAND
 * ============================================================
 *
 * Format:
 *
 * SPEED,<axis>,<steps_per_second>
 *
 * Examples:
 *
 * SPEED,1,500
 * SPEED,2,2000
 */

static void processSpeedCommand(
    const String &command
)
{
    /*
     * Locate separators.
     */

    int comma1 =
        command.indexOf(',');


    int comma2 =
        command.indexOf(
            ',',
            comma1 + 1
        );


    if (
        comma1 < 0 ||
        comma2 < 0
    )
    {
        Serial.println(
            "ERROR:SPEED_FORMAT"
        );

        return;
    }


    /*
     * Extract fields.
     */

    String axisString =
        command.substring(
            comma1 + 1,
            comma2
        );


    String speedString =
        command.substring(
            comma2 + 1
        );


    axisString.trim();

    speedString.trim();


    /*
     * Validate axis.
     */

    int axis =
        axisString.toInt();


    if (
        axis != 1 &&
        axis != 2
    )
    {
        Serial.println(
            "ERROR:INVALID_AXIS"
        );

        return;
    }


    /*
     * Validate requested SPS.
     */

    long requestedSpeed =
        speedString.toInt();


    if (
        requestedSpeed <= 0
    )
    {
        Serial.println(
            "ERROR:INVALID_SPEED"
        );

        return;
    }


    if (
        static_cast<unsigned long>(
            requestedSpeed
        )
        <
        MIN_STEP_SPS
        ||
        static_cast<unsigned long>(
            requestedSpeed
        )
        >
        MAX_STEP_SPS
    )
    {
        Serial.println(
            "ERROR:SPEED_LIMIT"
        );

        return;
    }


    /*
     * Apply speed.
     */

    bool success =
        setMotorStepFrequency(
            static_cast<uint8_t>(
                axis
            ),
            static_cast<unsigned long>(
                requestedSpeed
            )
        );


    if (!success)
    {
        Serial.println(
            "ERROR:SPEED_FAILED"
        );

        return;
    }


    /*
     * Confirmation.
     */

    Serial.print(
        "OK:SPEED,AXIS="
    );


    Serial.print(
        axis
    );


    Serial.print(
        ",SPS="
    );


    Serial.println(
        requestedSpeed
    );
}


/*
 * ============================================================
 * INITIALIZATION
 * ============================================================
 */

void initializeCommunication()
{
    Serial.begin(
        SERIAL_BAUD_RATE
    );


    delay(
        500
    );


    Serial.println();


    Serial.println(
        FIRMWARE_NAME
    );


    Serial.print(
        "FW_VERSION="
    );


    Serial.println(
        FIRMWARE_VERSION
    );


    Serial.println(
        "STATE=IDLE"
    );


    Serial.println(
        "READY"
    );
}


/*
 * ============================================================
 * SERIAL COMMAND PROCESSING
 * ============================================================
 */

void processSerialCommunication()
{
    if (
        Serial.available() <= 0
    )
    {
        return;
    }


    String command =
        Serial.readStringUntil(
            '\n'
        );


    command.trim();


    if (
        command.length() == 0
    )
    {
        return;
    }


    /*
     * --------------------------------------------------------
     * PING
     * --------------------------------------------------------
     */

    if (
        command == "PING"
    )
    {
        Serial.println(
            "PONG"
        );

        return;
    }


    /*
     * --------------------------------------------------------
     * ENABLE
     * --------------------------------------------------------
     */

    if (
        command == "ENABLE"
    )
    {
        enableMotors();


        Serial.println(
            "MOTORS=ENABLED"
        );

        return;
    }


    /*
     * --------------------------------------------------------
     * DISABLE
     * --------------------------------------------------------
     */

    if (
        command == "DISABLE"
    )
    {
        disableMotors();


        Serial.println(
            "MOTORS=DISABLED"
        );

        return;
    }


    /*
     * --------------------------------------------------------
     * STOP
     * --------------------------------------------------------
     */

    if (
        command == "STOP"
    )
    {
        stopMotor();


        Serial.println(
            "MOTOR=STOPPED"
        );

        return;
    }


    /*
     * --------------------------------------------------------
     * JOG FORWARD
     * --------------------------------------------------------
     */

    if (
        command ==
        "JOG_FORWARD"
    )
    {
        if (
            jogMotorForward()
        )
        {
            Serial.println(
                "MOTOR=FORWARD"
            );
        }
        else
        {
            Serial.println(
                "ERROR:MOTORS_DISABLED"
            );
        }


        return;
    }


    /*
     * --------------------------------------------------------
     * JOG REVERSE
     * --------------------------------------------------------
     */

    if (
        command ==
        "JOG_REVERSE"
    )
    {
        if (
            jogMotorReverse()
        )
        {
            Serial.println(
                "MOTOR=REVERSE"
            );
        }
        else
        {
            Serial.println(
                "ERROR:MOTORS_DISABLED"
            );
        }


        return;
    }


    /*
     * --------------------------------------------------------
     * STATUS
     * --------------------------------------------------------
     */

    if (
        command == "STATUS"
    )
    {
        /*
         * Enable state.
         */

        Serial.println(
            motorsEnabled()
                ? "MOTORS=ENABLED"
                : "MOTORS=DISABLED"
        );


        /*
         * Overall direction state.
         */

        MotorDirection direction =
            getMotorDirection();


        if (
            direction ==
            MotorDirection::FORWARD
        )
        {
            Serial.println(
                "MOTOR=FORWARD"
            );
        }

        else if (
            direction ==
            MotorDirection::REVERSE
        )
        {
            Serial.println(
                "MOTOR=REVERSE"
            );
        }

        else
        {
            Serial.println(
                "MOTOR=STOPPED"
            );
        }


        /*
         * Axis 1 SPS.
         */

        Serial.print(
            "AXIS1_SPS="
        );


        Serial.println(
            getMotorStepFrequency(
                1
            )
        );


        /*
         * Axis 2 SPS.
         */

        Serial.print(
            "AXIS2_SPS="
        );


        Serial.println(
            getMotorStepFrequency(
                2
            )
        );


        /*
         * Axis 1 active state.
         */

        Serial.print(
            "AXIS1_ACTIVE="
        );


        Serial.println(
            axisMotionActive(
                1
            )
                ? "YES"
                : "NO"
        );


        /*
         * Axis 2 active state.
         */

        Serial.print(
            "AXIS2_ACTIVE="
        );


        Serial.println(
            axisMotionActive(
                2
            )
                ? "YES"
                : "NO"
        );


        return;
    }


    /*
     * --------------------------------------------------------
     * SPEED
     * --------------------------------------------------------
     */

    if (
        command.startsWith(
            "SPEED,"
        )
    )
    {
        processSpeedCommand(
            command
        );


        return;
    }


    /*
     * --------------------------------------------------------
     * STEP
     * --------------------------------------------------------
     */

    if (
        command.startsWith(
            "STEP,"
        )
    )
    {
        processStepCommand(
            command
        );


        return;
    }


    /*
     * --------------------------------------------------------
     * UNKNOWN COMMAND
     * --------------------------------------------------------
     */

    Serial.print(
        "ERROR:UNKNOWN_COMMAND="
    );


    Serial.println(
        command
    );
}
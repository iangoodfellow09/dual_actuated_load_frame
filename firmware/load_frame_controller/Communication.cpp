#include <Arduino.h>
#include <math.h>

#include "Communication.h"
#include "Config.h"
#include "MotorController.h"
#include "PositionSensor.h"
#include "Trajectory.h"


static int splitCsv(
    const String &input,
    String *tokens,
    int maxTokens
)
{
    int count = 0;
    int start = 0;

    while (count < maxTokens)
    {
        int comma = input.indexOf(',', start);

        if (comma < 0)
        {
            tokens[count] = input.substring(start);
            tokens[count].trim();
            count++;
            break;
        }

        tokens[count] = input.substring(start, comma);
        tokens[count].trim();
        count++;
        start = comma + 1;
    }

    return count;
}


static bool parseAxis(
    const String &token,
    uint8_t &axisOut
)
{
    int axis = token.toInt();

    if (axis != 1 && axis != 2)
    {
        return false;
    }

    axisOut = static_cast<uint8_t>(axis);
    return true;
}


static void printAxisStatus(
    uint8_t axis
)
{
    Serial.print("AXIS");
    Serial.print(axis);
    Serial.print("_POS_STEPS=");
    Serial.println(getMotorPositionSteps(axis));

    Serial.print("AXIS");
    Serial.print(axis);
    Serial.print("_TARGET_STEPS=");
    Serial.println(getMotorTargetPositionSteps(axis));

    Serial.print("AXIS");
    Serial.print(axis);
    Serial.print("_SPS=");
    Serial.println(getMotorStepFrequency(axis));

    Serial.print("AXIS");
    Serial.print(axis);
    Serial.print("_ACTIVE=");
    Serial.println(axisMotionActive(axis) ? "YES" : "NO");

    Serial.print("AXIS");
    Serial.print(axis);
    Serial.print("_STEPS_PER_MM=");

    if (positionCalibrationValid(axis))
    {
        Serial.println(getPositionStepsPerMillimeter(axis), 6);

        Serial.print("AXIS");
        Serial.print(axis);
        Serial.print("_POS_MM=");
        Serial.println(readPositionMillimeters(axis), 6);
    }
    else
    {
        Serial.println("UNCALIBRATED");

        Serial.print("AXIS");
        Serial.print(axis);
        Serial.println("_POS_MM=UNCALIBRATED");
    }

    Serial.print("AXIS");
    Serial.print(axis);
    Serial.print("_SINE_CONFIGURED=");
    Serial.println(trajectoryAxisConfigured(axis) ? "YES" : "NO");

    if (trajectoryAxisConfigured(axis))
    {
        Serial.print("AXIS");
        Serial.print(axis);
        Serial.print("_SINE_AMPLITUDE_MM=");
        Serial.println(getTrajectoryAmplitudeMm(axis), 6);

        Serial.print("AXIS");
        Serial.print(axis);
        Serial.print("_SINE_FREQUENCY_HZ=");
        Serial.println(getTrajectoryFrequencyHz(axis), 6);

        Serial.print("AXIS");
        Serial.print(axis);
        Serial.print("_SINE_PHASE_DEG=");
        Serial.println(getTrajectoryPhaseDeg(axis), 6);

        Serial.print("AXIS");
        Serial.print(axis);
        Serial.print("_SINE_OFFSET_MM=");
        Serial.println(getTrajectoryOffsetMm(axis), 6);

        Serial.print("AXIS");
        Serial.print(axis);
        Serial.print("_SINE_PEAK_SPS=");
        Serial.println(getTrajectoryRequiredPeakSPS(axis), 2);

        Serial.print("AXIS");
        Serial.print(axis);
        Serial.print("_SINE_RECOMMENDED_SPS=");
        Serial.println(getTrajectoryRecommendedSPS(axis));

        Serial.print("AXIS");
        Serial.print(axis);
        Serial.print("_TRAJECTORY_TARGET_STEPS=");
        Serial.println(getTrajectoryTargetSteps(axis));
    }
}


static void processStepCommand(
    const String &command
)
{
    String tokens[4];
    int count = splitCsv(command, tokens, 4);

    if (count != 4)
    {
        Serial.println("ERROR:STEP_FORMAT");
        return;
    }

    uint8_t axis = 0;

    if (!parseAxis(tokens[1], axis))
    {
        Serial.println("ERROR:INVALID_AXIS");
        return;
    }

    long requestedSteps = tokens[2].toInt();

    if (requestedSteps <= 0)
    {
        Serial.println("ERROR:INVALID_STEPS");
        return;
    }

    if (
        static_cast<unsigned long>(requestedSteps) >
        MAX_MANUAL_STEPS
    )
    {
        Serial.println("ERROR:STEP_LIMIT");
        return;
    }

    String direction = tokens[3];
    direction.toUpperCase();

    bool forward = false;

    if (direction == "FWD")
    {
        forward = true;
    }
    else if (direction == "REV")
    {
        forward = false;
    }
    else
    {
        Serial.println("ERROR:INVALID_DIRECTION");
        return;
    }

    if (trajectoryRunning())
    {
        Serial.println("ERROR:TRAJECTORY_RUNNING");
        return;
    }

    if (!motorsEnabled())
    {
        Serial.println("ERROR:MOTORS_DISABLED");
        return;
    }

    if (axisMotionActive(axis))
    {
        Serial.println("ERROR:AXIS_BUSY");
        return;
    }

    if (!startMotion(
            axis,
            static_cast<unsigned long>(requestedSteps),
            forward
        ))
    {
        Serial.println("ERROR:STEP_FAILED");
        return;
    }

    Serial.print("OK:STEP,AXIS=");
    Serial.print(axis);
    Serial.print(",STEPS=");
    Serial.print(requestedSteps);
    Serial.print(",DIR=");
    Serial.print(forward ? "FWD" : "REV");
    Serial.print(",TARGET_STEPS=");
    Serial.println(getMotorTargetPositionSteps(axis));
}


static void processSpeedCommand(
    const String &command
)
{
    String tokens[3];
    int count = splitCsv(command, tokens, 3);

    if (count != 3)
    {
        Serial.println("ERROR:SPEED_FORMAT");
        return;
    }

    uint8_t axis = 0;

    if (!parseAxis(tokens[1], axis))
    {
        Serial.println("ERROR:INVALID_AXIS");
        return;
    }

    long requestedSPS = tokens[2].toInt();

    if (
        requestedSPS < static_cast<long>(MIN_STEP_SPS) ||
        requestedSPS > static_cast<long>(MAX_STEP_SPS)
    )
    {
        Serial.println("ERROR:SPEED_LIMIT");
        return;
    }

    if (trajectoryRunning())
    {
        Serial.println("ERROR:TRAJECTORY_RUNNING");
        return;
    }

    if (!setMotorStepFrequency(
            axis,
            static_cast<unsigned long>(requestedSPS)
        ))
    {
        Serial.println("ERROR:SPEED_FAILED");
        return;
    }

    Serial.print("OK:SPEED,AXIS=");
    Serial.print(axis);
    Serial.print(",SPS=");
    Serial.println(requestedSPS);
}


static void processCalibrationCommand(
    const String &command
)
{
    String tokens[3];
    int count = splitCsv(command, tokens, 3);

    if (count != 3)
    {
        Serial.println("ERROR:CAL_FORMAT");
        return;
    }

    uint8_t axis = 0;

    if (!parseAxis(tokens[1], axis))
    {
        Serial.println("ERROR:INVALID_AXIS");
        return;
    }

    if (
        trajectoryRunning() ||
        axisMotionActive(1) ||
        axisMotionActive(2)
    )
    {
        Serial.println("ERROR:MOTION_ACTIVE");
        return;
    }

    float stepsPerMm = tokens[2].toFloat();

    if (!setPositionStepsPerMillimeter(axis, stepsPerMm))
    {
        Serial.println("ERROR:INVALID_CALIBRATION");
        return;
    }

    Serial.print("OK:CAL,AXIS=");
    Serial.print(axis);
    Serial.print(",STEPS_PER_MM=");
    Serial.println(getPositionStepsPerMillimeter(axis), 6);
}


static void processZeroCommand(
    const String &command
)
{
    String tokens[2];
    int count = splitCsv(command, tokens, 2);

    if (count != 2)
    {
        Serial.println("ERROR:ZERO_FORMAT");
        return;
    }

    if (
        trajectoryRunning() ||
        axisMotionActive(1) ||
        axisMotionActive(2)
    )
    {
        Serial.println("ERROR:MOTION_ACTIVE");
        return;
    }

    String selection = tokens[1];
    selection.toUpperCase();

    if (selection == "ALL")
    {
        if (
            !zeroMotorPosition(1) ||
            !zeroMotorPosition(2)
        )
        {
            Serial.println("ERROR:ZERO_FAILED");
            return;
        }

        Serial.println("OK:ZERO,ALL");
        return;
    }

    uint8_t axis = 0;

    if (!parseAxis(selection, axis))
    {
        Serial.println("ERROR:INVALID_AXIS");
        return;
    }

    if (!zeroMotorPosition(axis))
    {
        Serial.println("ERROR:ZERO_FAILED");
        return;
    }

    Serial.print("OK:ZERO,AXIS=");
    Serial.println(axis);
}


static void processSineCommand(
    const String &command
)
{
    String tokens[6];
    int count = splitCsv(command, tokens, 6);

    if (count != 5 && count != 6)
    {
        Serial.println("ERROR:SINE_FORMAT");
        return;
    }

    if (trajectoryRunning())
    {
        Serial.println("ERROR:TRAJECTORY_RUNNING");
        return;
    }

    uint8_t axis = 0;

    if (!parseAxis(tokens[1], axis))
    {
        Serial.println("ERROR:INVALID_AXIS");
        return;
    }

    if (!positionCalibrationValid(axis))
    {
        Serial.println("ERROR:AXIS_UNCALIBRATED");
        return;
    }

    float amplitudeMm = tokens[2].toFloat();
    float frequencyHz = tokens[3].toFloat();
    float phaseDeg = tokens[4].toFloat();
    float offsetMm = count == 6 ? tokens[5].toFloat() : 0.0f;

    if (!configureSineTrajectory(
            axis,
            amplitudeMm,
            frequencyHz,
            phaseDeg,
            offsetMm
        ))
    {
        Serial.println("ERROR:SINE_INVALID_OR_UNSAFE");
        return;
    }

    Serial.print("OK:SINE,AXIS=");
    Serial.print(axis);
    Serial.print(",AMP_MM=");
    Serial.print(getTrajectoryAmplitudeMm(axis), 6);
    Serial.print(",FREQ_HZ=");
    Serial.print(getTrajectoryFrequencyHz(axis), 6);
    Serial.print(",PHASE_DEG=");
    Serial.print(getTrajectoryPhaseDeg(axis), 6);
    Serial.print(",OFFSET_MM=");
    Serial.print(getTrajectoryOffsetMm(axis), 6);
    Serial.print(",PEAK_SPS=");
    Serial.print(getTrajectoryRequiredPeakSPS(axis), 2);
    Serial.print(",RECOMMENDED_SPS=");
    Serial.println(getTrajectoryRecommendedSPS(axis));
}


static void processSineOffCommand(
    const String &command
)
{
    String tokens[2];
    int count = splitCsv(command, tokens, 2);

    if (count != 2)
    {
        Serial.println("ERROR:SINEOFF_FORMAT");
        return;
    }

    uint8_t axis = 0;

    if (!parseAxis(tokens[1], axis))
    {
        Serial.println("ERROR:INVALID_AXIS");
        return;
    }

    if (!disableTrajectoryAxis(axis))
    {
        Serial.println("ERROR:SINEOFF_FAILED");
        return;
    }

    Serial.print("OK:SINEOFF,AXIS=");
    Serial.println(axis);
}


static void printHelp()
{
    Serial.println("COMMANDS:");
    Serial.println("PING");
    Serial.println("ENABLE");
    Serial.println("DISABLE");
    Serial.println("STOP");
    Serial.println("STATUS");
    Serial.println("HELP");
    Serial.println("STEP,<axis>,<steps>,FWD|REV");
    Serial.println("SPEED,<axis>,<steps_per_second>");
    Serial.println("CAL,<axis>,<steps_per_mm>");
    Serial.println("ZERO,<axis|ALL>");
    Serial.println("SINE,<axis>,<amplitude_mm>,<frequency_hz>,<phase_deg>[,<offset_mm>]");
    Serial.println("SINEOFF,<axis>");
    Serial.println("START");
    Serial.println("JOG_FORWARD");
    Serial.println("JOG_REVERSE");
}


void initializeCommunication()
{
    Serial.begin(SERIAL_BAUD_RATE);
    Serial.setTimeout(SERIAL_TIMEOUT_MS);

    delay(250);

    Serial.println();
    Serial.println(FIRMWARE_NAME);
    Serial.print("FW_VERSION=");
    Serial.println(FIRMWARE_VERSION);
    Serial.println("MODE=OPEN_LOOP_STEP_FEED_FORWARD");
    Serial.println("LOAD_CELL_FEEDBACK=DISABLED");
    Serial.println("READY");
}


void processSerialCommunication()
{
    if (Serial.available() <= 0)
    {
        return;
    }

    String command = Serial.readStringUntil('\n');
    command.trim();

    if (command.length() == 0)
    {
        return;
    }

    String upperCommand = command;
    upperCommand.toUpperCase();

    if (upperCommand == "PING")
    {
        Serial.println("PONG");
        return;
    }

    if (upperCommand == "HELP")
    {
        printHelp();
        return;
    }

    if (upperCommand == "ENABLE")
    {
        enableMotors();
        Serial.println("MOTORS=ENABLED");
        return;
    }

    if (upperCommand == "DISABLE")
    {
        stopTrajectory();
        disableMotors();
        Serial.println("MOTORS=DISABLED");
        return;
    }

    if (upperCommand == "STOP")
    {
        stopTrajectory();
        stopMotor();
        Serial.println("MOTOR=STOPPED");
        return;
    }

    if (upperCommand == "START")
    {
        if (!motorsEnabled())
        {
            Serial.println("ERROR:MOTORS_DISABLED");
            return;
        }

        if (!startTrajectory())
        {
            Serial.println("ERROR:TRAJECTORY_NOT_READY");
            return;
        }

        Serial.println("TRAJECTORY=RUNNING");
        return;
    }

    if (upperCommand == "JOG_FORWARD")
    {
        Serial.println(
            jogMotorForward()
                ? "MOTOR=FORWARD"
                : "ERROR:MOTORS_DISABLED"
        );
        return;
    }

    if (upperCommand == "JOG_REVERSE")
    {
        Serial.println(
            jogMotorReverse()
                ? "MOTOR=REVERSE"
                : "ERROR:MOTORS_DISABLED"
        );
        return;
    }

    if (upperCommand == "STATUS")
    {
        Serial.println(
            motorsEnabled()
                ? "MOTORS=ENABLED"
                : "MOTORS=DISABLED"
        );

        Serial.println(
            trajectoryRunning()
                ? "TRAJECTORY=RUNNING"
                : "TRAJECTORY=STOPPED"
        );

        if (trajectoryRunning())
        {
            Serial.print("TRAJECTORY_TIME_S=");
            Serial.println(getTrajectoryElapsedSeconds(), 4);
        }

        MotorDirection direction = getMotorDirection();

        if (direction == MotorDirection::FORWARD)
        {
            Serial.println("MOTOR=FORWARD");
        }
        else if (direction == MotorDirection::REVERSE)
        {
            Serial.println("MOTOR=REVERSE");
        }
        else
        {
            Serial.println("MOTOR=STOPPED");
        }

        printAxisStatus(1);
        printAxisStatus(2);
        return;
    }

    if (upperCommand.startsWith("STEP,"))
    {
        processStepCommand(command);
        return;
    }

    if (upperCommand.startsWith("SPEED,"))
    {
        processSpeedCommand(command);
        return;
    }

    if (upperCommand.startsWith("CAL,"))
    {
        processCalibrationCommand(command);
        return;
    }

    if (upperCommand.startsWith("ZERO,"))
    {
        processZeroCommand(command);
        return;
    }

    if (upperCommand.startsWith("SINEOFF,"))
    {
        processSineOffCommand(command);
        return;
    }

    if (upperCommand.startsWith("SINE,"))
    {
        processSineCommand(command);
        return;
    }

    Serial.print("ERROR:UNKNOWN_COMMAND=");
    Serial.println(command);
}

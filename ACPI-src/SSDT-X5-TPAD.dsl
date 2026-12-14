// X5HP4NAG N.1.08MRO14 only. Both original _STA methods are renamed
// to XSTA by the paired DSDT patches. Preserve the original HID descriptor
// (_DSM), 0x2C I2C resource, pin and all non-Darwin behaviour.
DefinitionBlock ("", "SSDT", 2, "WUJIE", "X5TPAD", 0x00000001)
{
    External (\_SB.IC1E, FieldUnitObj)
    External (\_SB.I2CB, DeviceObj)
    External (\_SB.I2CB.XSTA, MethodObj)
    External (\_SB.I2CB.TPAD, DeviceObj)
    External (\_SB.I2CB.TPAD.XSTA, MethodObj)

    Scope (\_SB.I2CB)
    {
        Method (_STA, 0, NotSerialized)
        {
            // Bypass the Windows-version gate, never the controller enable bit.
            If (_OSI ("Darwin"))
            {
                If (\_SB.IC1E == One) { Return (0x0F) }
                Return (Zero)
            }
            Return (XSTA ())
        }
    }

    Scope (\_SB.I2CB.TPAD)
    {
        Method (_STA, 0, NotSerialized)
        {
            // TPID may not yet be readable from the EC during enumeration.
            If (_OSI ("Darwin")) { Return (0x0F) }
            Return (XSTA ())
        }
    }
}

package libcore.util;

/** Author: 烁云辉霞. Equivalent hex formatting for the ROM framework's removed overload. */
public final class HexCompatV2 {
    private HexCompatV2() {}

    public static String encodeToString(byte[] input) {
        return encodeToString(input, true);
    }

    public static String encodeToString(byte[] input, boolean upperCase) {
        char[] alphabet = (upperCase ? "0123456789ABCDEF" : "0123456789abcdef").toCharArray();
        char[] result = new char[input.length * 2];
        for (int i = 0; i < input.length; i++) {
            result[2 * i] = alphabet[(input[i] & 255) >>> 4];
            result[2 * i + 1] = alphabet[input[i] & 15];
        }
        return new String(result);
    }
}

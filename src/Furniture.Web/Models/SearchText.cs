using System.Text.RegularExpressions;

namespace Furniture.Web.Models;

internal static class SearchText
{
    public static string CaseInsensitivePattern(string text) => string.Concat(text.Trim().Select(character =>
    {
        var lower = char.ToLowerInvariant(character);
        var upper = char.ToUpperInvariant(character);
        return lower == upper ? Regex.Escape(character.ToString()) : $"[{lower}{upper}]";
    }));
}

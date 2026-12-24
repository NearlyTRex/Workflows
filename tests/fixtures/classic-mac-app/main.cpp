// Beeps once per word, through the Toolbox and the C++ library both.
#include <Events.h>
#include <Fonts.h>
#include <Quickdraw.h>
#include <Windows.h>

#include <string>
#include <vector>

int main()
{
    // Carbon sets these up itself.
#if !TARGET_API_MAC_CARBON
    InitGraf(&qd.thePort);
    InitFonts();
    InitWindows();
#endif
    const std::vector<std::string> words{"classic", "mac"};
    for (const auto& word : words)
    {
        SysBeep(static_cast<short>(word.size()));
    }
    return 0;
}

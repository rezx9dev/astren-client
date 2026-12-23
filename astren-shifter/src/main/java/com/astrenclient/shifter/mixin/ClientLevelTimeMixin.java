package com.astrenclient.shifter.mixin;

import com.astrenclient.shifter.ShifterClient;
import com.astrenclient.shifter.core.ShifterModule;
import net.minecraft.client.multiplayer.ClientLevel;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

import java.util.Locale;

/**
 * Client-side Time & Weather (rain + thunder) override for the TimeChanger module.
 */
@Mixin(ClientLevel.class)
public final class ClientLevelTimeMixin {
    @Inject(method = "getDayTime", at = @At("RETURN"), cancellable = true, require = 0)
    private void astrenShifter$overrideDayTime(CallbackInfoReturnable<Long> cir) {
        ShifterClient client = ShifterClient.get();
        if (!client.isModuleEnabled("timechanger")) return;
        ShifterModule mod = client.config().registry.get("timechanger");
        String preset = mod != null ? mod.stringSetting("time_preset", "sunset") : "sunset";
        long mapped = switch (preset.toLowerCase(Locale.ROOT)) {
            case "day" -> 1000L;
            case "noon" -> 6000L;
            case "midnight" -> 18000L;
            default -> 12500L;
        };
        cir.setReturnValue(mapped);
    }

    @Inject(method = "getRainLevel", at = @At("RETURN"), cancellable = true, require = 0)
    private void astrenShifter$clearRain(float delta, CallbackInfoReturnable<Float> cir) {
        ShifterClient client = ShifterClient.get();
        if (!client.isModuleEnabled("timechanger")) return;
        ShifterModule mod = client.config().registry.get("timechanger");
        if (mod != null && mod.boolSetting("clear_weather", true)) {
            cir.setReturnValue(0.0f);
        }
    }

    @Inject(method = "getThunderLevel", at = @At("RETURN"), cancellable = true, require = 0)
    private void astrenShifter$clearThunder(float delta, CallbackInfoReturnable<Float> cir) {
        ShifterClient client = ShifterClient.get();
        if (!client.isModuleEnabled("timechanger")) return;
        ShifterModule mod = client.config().registry.get("timechanger");
        if (mod != null && mod.boolSetting("clear_weather", true)) {
            cir.setReturnValue(0.0f);
        }
    }
}

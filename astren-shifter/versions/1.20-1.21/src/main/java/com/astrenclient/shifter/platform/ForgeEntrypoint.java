package com.astrenclient.shifter.platform;

import com.astrenclient.shifter.ShifterClient;
import com.astrenclient.shifter.core.ShifterModule;
import com.astrenclient.shifter.render.HudOverlayRenderer;
import com.astrenclient.shifter.render.HudEditorScreen;
import com.astrenclient.shifter.render.ShifterMenuScreen;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;
import net.minecraftforge.client.event.RegisterKeyMappingsEvent;
import net.minecraftforge.client.event.RenderGuiOverlayEvent;
import net.minecraftforge.common.MinecraftForge;
import net.minecraftforge.event.TickEvent;
import net.minecraftforge.fml.common.Mod;
import net.minecraftforge.fml.javafmlmod.FMLJavaModLoadingContext;
import net.minecraftforge.fml.loading.FMLPaths;
import org.lwjgl.glfw.GLFW;

/**
 * Forge client entrypoint for AstrenShifter (Wave 1: 1.20.1).
 */
@Mod(ShifterClient.MOD_ID)
public final class ForgeEntrypoint {
    private final KeyMapping openMenuKey = new KeyMapping("key.astren_shifter.menu", GLFW.GLFW_KEY_RIGHT_SHIFT, "category.astren_shifter");
    private final KeyMapping zoomKey = new KeyMapping("key.astren_shifter.zoom", GLFW.GLFW_KEY_C, "category.astren_shifter");
    private final KeyMapping toggleSprintKey = new KeyMapping("key.astren_shifter.togglesprint", GLFW.GLFW_KEY_I, "category.astren_shifter");
    private final KeyMapping toggleSneakKey = new KeyMapping("key.astren_shifter.togglesneak", GLFW.GLFW_KEY_K, "category.astren_shifter");
    private final KeyMapping freelookKey = new KeyMapping("key.astren_shifter.freelook", GLFW.GLFW_KEY_LEFT_ALT, "category.astren_shifter");
    private Double savedGamma = null;
    private boolean wasApplyingSprint = false;
    private boolean wasApplyingSneak = false;
    private boolean rshiftWasDown = false;

    public ForgeEntrypoint() {
        ShifterClient.init(FMLPaths.CONFIGDIR.get());
        FMLJavaModLoadingContext.get().getModEventBus().addListener(this::onRegisterKeys);
        MinecraftForge.EVENT_BUS.addListener(this::onClientTick);
        MinecraftForge.EVENT_BUS.addListener(this::onRenderOverlay);
    }

    private void onRegisterKeys(RegisterKeyMappingsEvent event) {
        event.register(openMenuKey);
        event.register(zoomKey);
        event.register(toggleSprintKey);
        event.register(toggleSneakKey);
        event.register(freelookKey);
    }

    private void onClientTick(TickEvent.ClientTickEvent event) {
        if (event.phase != TickEvent.Phase.END) return;
        Minecraft mc = Minecraft.getInstance();
        ShifterClient client = ShifterClient.get();
        boolean triggerOpen = false;
        while (openMenuKey.consumeClick()) {
            triggerOpen = true;
        }
        long win = (mc.getWindow() != null) ? mc.getWindow().getWindow() : GLFW.glfwGetCurrentContext();
        boolean rshiftDown = win != 0L && GLFW.glfwGetKey(win, GLFW.GLFW_KEY_RIGHT_SHIFT) == GLFW.GLFW_PRESS;
        boolean rshiftEdge = rshiftDown && !rshiftWasDown;
        rshiftWasDown = rshiftDown;
        if (!triggerOpen && rshiftEdge && mc.screen == null
            && (openMenuKey.isDefault() || openMenuKey.isUnbound())) {
            triggerOpen = true;
        }
        ShifterMenuScreen.syncOpenFromScreen(mc.screen);
        HudEditorScreen.syncOpenFromScreen(mc.screen);
        if (triggerOpen && mc.screen == null && !ShifterMenuScreen.isOpen() && !HudEditorScreen.isOpen()) {
            mc.setScreen(new ShifterMenuScreen());
        }
        while (toggleSprintKey.consumeClick()) {
            if (client.isModuleEnabled("togglesprint")) client.toggleSprint();
        }
        ShifterModule tsMod = client.config().registry.get("togglesprint");
        boolean allowSneak = client.isModuleEnabled("togglesprint") && tsMod != null && tsMod.boolSetting("toggle_sneak", false);
        while (toggleSneakKey.consumeClick()) {
            if (allowSneak) client.toggleSneak();
        }
        ShifterModule flMod = client.config().registry.get("freelook");
        if (client.isModuleEnabled("freelook")) {
            boolean holdMode = flMod == null || flMod.boolSetting("hold_mode", true);
            if (holdMode) {
                client.setFreelookActive(freelookKey.isDown());
            } else {
                while (freelookKey.consumeClick()) {
                    client.setFreelookActive(!client.isFreelookActive());
                }
            }
        } else {
            client.setFreelookActive(false);
        }

        client.zoom().setZooming(client.isModuleEnabled("zoom") && zoomKey.isDown());
        if (mc.player != null) {
            boolean wantSprint = client.isModuleEnabled("togglesprint") && client.isSprintToggled();
            if (wantSprint) {
                mc.options.keySprint.setDown(true);
                wasApplyingSprint = true;
            } else if (wasApplyingSprint) {
                mc.options.keySprint.setDown(false);
                wasApplyingSprint = false;
            }
            boolean wantSneak = allowSneak && client.isSneakToggled() && mc.screen == null;
            if (wantSneak) {
                mc.options.keyShift.setDown(true);
                wasApplyingSneak = true;
            } else if (wasApplyingSneak) {
                mc.options.keyShift.setDown(false);
                wasApplyingSneak = false;
            }
            if (mc.player.hurtTime > 0) {
                client.combat().recordDamageTaken();
            }
        }
        try {
            if (client.isModuleEnabled("fullbright")) {
                ShifterModule fb = client.config().registry.get("fullbright");
                double rawTarget = fb != null ? fb.doubleSetting("gamma", 15.0) : 15.0;
                double target = Math.max(0.0, Math.min(1.0, rawTarget));
                if (savedGamma == null) savedGamma = mc.options.gamma().get();
                if (Math.abs(mc.options.gamma().get() - target) > 0.05) {
                    mc.options.gamma().set(target);
                }
            } else if (savedGamma != null) {
                mc.options.gamma().set(savedGamma);
                savedGamma = null;
            }
        } catch (Exception ignored) {
        }
    }

    private void onRenderOverlay(RenderGuiOverlayEvent.Post event) {
        HudOverlayRenderer.render(event.getGuiGraphics(), Minecraft.getInstance());
    }
}

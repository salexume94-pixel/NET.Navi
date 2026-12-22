using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Speech.Recognition;
using System.Speech.Synthesis;

class NoraVoice {
  static RecognizerInfo Recognizer() {
    return SpeechRecognitionEngine.InstalledRecognizers().FirstOrDefault(
      r => r.Culture.Name.Equals("en-US", StringComparison.OrdinalIgnoreCase));
  }
  static SpeechRecognitionEngine Engine(RecognizerInfo info) {
    if (info == null) throw new InvalidOperationException("No en-US offline Windows recognizer installed.");
    var engine = new SpeechRecognitionEngine(info.Id);
    engine.LoadGrammar(new DictationGrammar());
    engine.InitialSilenceTimeout = TimeSpan.FromSeconds(5);
    engine.EndSilenceTimeout = TimeSpan.FromMilliseconds(1100);
    return engine;
  }
  static int Main(string[] args) {
    Console.InputEncoding = new UTF8Encoding(false);
    Console.OutputEncoding = new UTF8Encoding(false);
    try {
      var command = args.Length == 1 ? args[0] : "Check";
      using (var synth = new SpeechSynthesizer()) {
        var info = Recognizer();
        if (command == "Check") {
          Console.WriteLine("Offline Windows recognizers: " + string.Join(", ",
            SpeechRecognitionEngine.InstalledRecognizers().Select(r => r.Culture.Name)));
          Console.WriteLine("Enabled voices: " + string.Join(", ",
            synth.GetInstalledVoices().Where(v=>v.Enabled).Select(v=>v.VoiceInfo.Name)));
          return 0;
        }
        if (command == "Speak") {
          string text = Console.In.ReadToEnd();
          if (!string.IsNullOrWhiteSpace(text)) synth.Speak(text);
          return 0;
        }
        using (var engine = Engine(info)) {
          if (command == "Listen") {
            engine.SetInputToDefaultAudioDevice();
            var heard = engine.Recognize(TimeSpan.FromSeconds(12));
            if (heard != null) Console.WriteLine(heard.Text);
            return 0;
          }
          if (command == "Test") {
            using (var wave = new MemoryStream()) {
              synth.SetOutputToWaveStream(wave);
              synth.Speak("Please use the blue door. No, I mean the green door.");
              synth.SetOutputToNull();
              wave.Position = 0;
              engine.SetInputToWaveStream(wave);
              var heard = engine.Recognize(TimeSpan.FromSeconds(8));
              if (heard == null) throw new InvalidOperationException("Offline waveform was not recognized.");
              Console.WriteLine("Synthesized non-microphone fixture: " + heard.Text);
              if (heard.Text.IndexOf("green", StringComparison.OrdinalIgnoreCase) < 0 ||
                  heard.Text.IndexOf("door", StringComparison.OrdinalIgnoreCase) < 0)
                throw new InvalidOperationException("Missed corrected instruction in audio fixture.");
              Console.WriteLine("OFFLINE WINDOWS SPEECH: PASS");
              return 0;
            }
          }
        }
        throw new ArgumentException("Unknown speech operation.");
      }
    } catch (Exception e) { Console.Error.WriteLine(e.Message); return 1; }
  }
}


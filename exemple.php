<?php
// Exemple : piloter TiltoCore via son serveur TCP (port 8868 par defaut ;
// le meme que dans Reglages > Serveur TCP)

class TiltoCore {
    private $s;

    function __construct($host = '127.0.0.1', $port = 8868, $motdepasse = '') {
        $this->s = fsockopen($host, $port, $errno, $errstr, 5);
        if (!$this->s) throw new Exception("Connexion impossible : $errstr");
        stream_set_timeout($this->s, 20);
        $this->ligne();                         // banniere +OK
        if ($motdepasse !== '') $this->cmd("AUTH $motdepasse");
    }

    private function ligne() {
        return rtrim(fgets($this->s), "\r\n");
    }

    // Commande simple : renvoie la ligne +OK (exception si -ERR)
    function cmd($c) {
        fwrite($this->s, $c . "\r\n");
        $r = $this->ligne();
        if (strncmp($r, '+OK', 3) !== 0) throw new Exception($r);
        return $r;
    }

    // Commande multi-lignes (CHANNELS, LIST, SINCE, RETR, LAST, HELP)
    function cmdMulti($c) {
        $this->cmd($c);
        $lignes = [];
        while (($l = $this->ligne()) !== '.') {
            if (substr($l, 0, 2) === '..') $l = substr($l, 1);
            $lignes[] = $l;
        }
        return $lignes;
    }

    function canal($c)      { return $this->cmd("CHAN $c"); }
    function envoyer($txt)  { return $this->cmd("SEND $txt"); }
    function dernier()      { return $this->cmdMulti("LAST"); }

    function liste($depuis = null) {
        $res = [];
        foreach ($this->cmdMulti($depuis === null ? "LIST" : "SINCE $depuis") as $l) {
            [$n, $date, $canal, $de, $texte] = explode("\t", $l, 5);
            $res[] = compact('n', 'date', 'canal', 'de', 'texte');
        }
        return $res;
    }

    function __destruct() { if ($this->s) { fwrite($this->s, "QUIT\r\n"); fclose($this->s); } }
}

// --- utilisation
$mc = new TiltoCore();
$mc->canal('#liege');
$mc->envoyer('Bonjour depuis PHP');
print_r($mc->liste());
print_r($mc->dernier());
